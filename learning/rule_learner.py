"""대화형 전략 학습 — 사용자가 채팅으로 배운 투자 지식을 '규칙 제안'으로 변환.

대원칙: 채팅은 규칙을 만들지 않는다. 채팅은 '규칙 제안서'를 만들고,
규칙은 사람 승인으로만 태어난다. (실행되는 것은 DSL뿐, 자연어는 참고 기록용)

파이프라인: ①지식추출 → ②RAG 교차검증 → ③DSL 변환 → ④충돌검사 → ⑤영향 시뮬 → 제안(pending)
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from db.database import SessionLocal
from db.models import MetricRegistry, Strategy, StrategyProposal, StrategyRuleRow
from strategy.dsl import METRIC_BOUNDS, StrategyRule, validate_rule
from strategy.rule_engine import find_conflicts


class ExtractedKnowledge(BaseModel):
    """①단계: 발화에서 추출한 투자 지식."""
    is_strategy_related: bool = Field(description="매매 규칙으로 변환 가능한 내용인가")
    claim: str = Field(description="사용자가 배운 핵심 주장")
    ambiguities: list[str] = Field(description="규칙화에 필요한데 빠진 정보 (예: 임계값)")


class DraftedRule(BaseModel):
    """③단계: DSL로 변환된 규칙 초안."""
    name: str = Field(description="규칙 이름 (예: 고PER 종목 매수 제외)")
    rule_type: Literal["entry_filter", "exit_trigger", "position_limit", "veto"]
    metric: str = Field(description="metric_registry에 있는 지표만")
    operator: Literal[">", ">=", "<", "<=", "=="]
    value: float
    action_params: dict = Field(default_factory=dict)
    explanation: str = Field(description="이 규칙이 실제로 어떻게 동작하는지 한 문장")


def _llm():
    from langchain_openai import ChatOpenAI
    from config import settings
    return ChatOpenAI(model=settings.MAIN_MODEL, temperature=0)


def _rag_verify(claim: str) -> dict:
    """②단계: FinShibainu RAG로 학습 내용의 타당성 교차 검증 (Phase 1 자산 재사용)."""
    try:
        from rag.pipeline import get_retriever
        docs = get_retriever().invoke(claim)
    except Exception as e:
        return {"status": "unavailable", "note": f"RAG 조회 실패: {e}", "citations": []}
    if not docs:
        return {"status": "not_found", "note": "공신력 자료에서 관련 내용을 찾지 못함",
                "citations": []}

    context = "\n\n".join(d.page_content[:400] for d in docs[:3])
    verdict = _llm().invoke([
        ("system",
         "너는 검증자다. [참고 자료]를 근거로 [사용자 주장]이 부합하는지 판단하라. "
         "판정은 '부합' | '상충' | '미확인' 중 하나로 시작하고, 한 문장으로 이유를 덧붙여라. "
         "자료에 없으면 '미확인'이라고 하라."),
        ("user", f"[참고 자료]\n{context}\n\n[사용자 주장]\n{claim}"),
    ]).content

    status = ("agree" if verdict.startswith("부합")
              else "conflict" if verdict.startswith("상충") else "unknown")
    return {"status": status, "note": verdict,
            "citations": [{"row_id": d.metadata.get("row_id"),
                           "source": d.metadata.get("source")} for d in docs[:3]]}


def _impact_preview(rule: StrategyRule) -> dict:
    """⑤단계: 최근 판단로그에 규칙을 가상 적용 — 승인 시 무엇이 달라지는가."""
    from db.models import DecisionLog
    from strategy.rule_engine import rule_fires

    with SessionLocal() as s:
        logs = (s.query(DecisionLog).order_by(DecisionLog.id.desc()).limit(20).all())

    affected, total_orders = 0, 0
    for d in logs:
        for rc in (d.risk_checks or []):
            total_orders += 1
            metrics = ((d.signals or {}).get("symbols", {}) or {}).get(rc["symbol"], {})
            if rule.rule_type == "entry_filter" and rc["side"] == "BUY":
                if rule_fires(rule, metrics):
                    affected += 1
            elif rule.rule_type == "exit_trigger" and rule_fires(rule, metrics):
                affected += 1

    return {
        "window": f"최근 판단로그 {len(logs)}건",
        "orders_examined": total_orders,
        "orders_affected": affected,
        "summary": (f"이 규칙이 활성화되어 있었다면 최근 주문 후보 {total_orders}건 중 "
                    f"{affected}건이 영향을 받았을 것입니다."
                    if total_orders else "비교할 판단 기록이 아직 없습니다."),
    }


def learn_from_message(message: str, conversation_id: Optional[str] = None) -> dict:
    """채팅 발화 → 규칙 제안(pending). 전략은 이 함수에서 절대 바뀌지 않는다."""
    llm = _llm()

    # ── ① 지식 추출 ──
    try:
        extracted: ExtractedKnowledge = llm.with_structured_output(
            ExtractedKnowledge, method="json_schema", strict=True
        ).invoke([
            ("system",
             "너는 투자 전략 학습 보조자다. 사용자 발화에서 '매매 규칙으로 변환 가능한 "
             "투자 지식'을 추출하라. 단순 질문·잡담·시세 조회 요청은 "
             "is_strategy_related=false 로 판정하라. 규칙화에 필요한 임계값(예: PER 몇 배 "
             "이상)이 발화에 없으면 ambiguities에 적어라."),
            ("user", message),
        ])
    except Exception as e:
        return {"ok": False, "error": f"지식 추출 실패: {e}"}

    if not extracted.is_strategy_related:
        return {"ok": False, "reason": "not_strategy",
                "message": "이 대화에서 매매 규칙으로 만들 만한 내용을 찾지 못했습니다."}

    if extracted.ambiguities:
        return {"ok": False, "reason": "need_clarification",
                "claim": extracted.claim, "questions": extracted.ambiguities,
                "message": "규칙으로 만들려면 기준값이 필요합니다. 아래를 정해주세요."}

    # ── ② RAG 교차 검증 ──
    rag = _rag_verify(extracted.claim)

    # ── ③ DSL 변환 (지원 지표 화이트리스트 제공) ──
    with SessionLocal() as s:
        metrics = s.query(MetricRegistry).filter_by(is_available=True).all()
        available = {m.metric for m in metrics}
        metric_desc = "\n".join(
            f"- {m.metric}: {m.description} "
            f"(허용범위 {METRIC_BOUNDS.get(m.metric, ('제한없음',))[0]}~"
            f"{METRIC_BOUNDS.get(m.metric, ('', '제한없음'))[-1]})"
            for m in metrics)

    try:
        draft: DraftedRule = llm.with_structured_output(
            DraftedRule, method="json_schema", strict=True
        ).invoke([
            ("system",
             "사용자의 투자 지식을 실행 가능한 매매 규칙(DSL)으로 변환하라.\n"
             f"[사용 가능한 지표 — 이 목록에 없는 지표는 절대 쓰지 마라]\n{metric_desc}\n\n"
             "rule_type 의미: entry_filter=조건 충족 시 매수 후보에서 제외 | "
             "exit_trigger=조건 충족 시 매도 | position_limit=비중 상한 | "
             "veto=조건 충족 시 전체 주문 중단.\n"
             "exit_trigger면 action_params에 {\"sell_scope\": \"full\"} 을, "
             "position_limit이면 {\"max_weight_pct\": 숫자} 를 넣어라."),
            ("user", f"사용자 지식: {extracted.claim}\n원문: {message}"),
        ])
    except Exception as e:
        return {"ok": False, "error": f"규칙 변환 실패: {e}"}

    # ── 코드 검증: 화이트리스트 + 수치 범위 ──
    rule = StrategyRule(
        name=draft.name, rule_type=draft.rule_type,
        conditions=[{"metric": draft.metric, "operator": draft.operator,
                     "value": draft.value}],
        action_params=draft.action_params,
        source="user_learning", user_statement=message,
        source_conversation_id=conversation_id,
    )
    errors = validate_rule(rule, available)
    if errors:
        return {"ok": False, "reason": "unsupported",
                "errors": errors,
                "message": ("현재 시스템이 지원하지 않는 지표이거나 값이 허용 범위를 "
                            "벗어났습니다. 지표 추가 요청으로 기록해두겠습니다.")}

    # ── ④ 충돌 검사 ──
    with SessionLocal() as s:
        existing = [StrategyRule(rule_id=str(r.rule_id), name=r.name,
                                 rule_type=r.rule_type, conditions=r.conditions,
                                 status="active")
                    for r in s.query(StrategyRuleRow).filter_by(status="active")]
        active_count = len(existing)
    conflicts = find_conflicts(rule, existing)

    # ── ⑤ 영향 시뮬레이션 ──
    impact = _impact_preview(rule)

    # ── 제안 저장 (pending) ──
    with SessionLocal() as s:
        prop = StrategyProposal(
            kind="rule_add",
            title=draft.name,
            payload={"rule": {"name": rule.name, "rule_type": rule.rule_type,
                              "conditions": [c.model_dump() for c in rule.conditions],
                              "action_params": rule.action_params}},
            rationale=f"{extracted.claim}\n\n동작: {draft.explanation}",
            counter_evidence=(rag["note"] if rag["status"] == "conflict"
                              else "공신력 자료와 상충하지 않음" if rag["status"] == "agree"
                              else "공신력 자료에서 확인되지 않음 — 검증 필요"),
            rag_verification=rag,
            impact_preview=impact,
            conflicts=conflicts,
            source="chat",
            source_conversation_id=conversation_id,
            user_statement=message,
        )
        s.add(prop)
        s.commit()
        pid = prop.id

    return {"ok": True, "proposal_id": pid, "title": draft.name,
            "explanation": draft.explanation, "rag": rag,
            "conflicts": conflicts, "impact": impact,
            "active_rule_count": active_count,
            "warning": ("활성 규칙이 10개에 도달했습니다 — 승인하려면 기존 규칙을 "
                        "먼저 은퇴시키세요." if active_count >= 10 else None)}
