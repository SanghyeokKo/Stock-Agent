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
    # ── strict 모드는 자유형식 dict를 허용하지 않으므로 개별 필드로 분해 ──
    sell_scope: Literal["full", "half"] = Field(
        default="full", description="exit_trigger일 때 매도 비율 (전량/절반)")
    max_weight_pct: float = Field(
        default=0.0, description="position_limit일 때 비중 상한(%), 그 외 0")
    explanation: str = Field(description="이 규칙이 실제로 어떻게 동작하는지 한 문장")

    def to_action_params(self) -> dict:
        """rule_type에 맞는 action_params dict로 변환 (DB 저장용)."""
        if self.rule_type == "exit_trigger":
            return {"sell_scope": self.sell_scope}
        if self.rule_type == "position_limit":
            return {"max_weight_pct": self.max_weight_pct}
        return {}


class RuleFeedback(BaseModel):
    """규칙의 실용성에 대한 LLM 의견 (막지는 않고 조언만)."""
    practicality: Literal["good", "caution", "impractical"] = Field(
        description="good=합리적, caution=주의 필요, impractical=실전에서 문제 소지")
    comment: str = Field(description="한두 문장의 구체적 의견 (예: '이 기준이면 매수할 종목이 거의 없습니다')")


def _llm():
    from langchain_openai import ChatOpenAI
    from config import settings
    return ChatOpenAI(model=settings.MAIN_MODEL, temperature=0)


def _get_rag_docs(claim: str):
    """Phase 1 RAG 검색기 호출 — 프로젝트마다 함수명이 다를 수 있어 여러 경로를 시도."""
    # 1) 흔한 이름들 순서대로 시도
    import importlib
    for module_name, attr in [
        ("rag.pipeline", "get_retriever"),
        ("rag.pipeline", "retriever"),
        ("rag.retriever", "get_retriever"),
        ("graph.nodes", "get_retriever"),
    ]:
        try:
            mod = importlib.import_module(module_name)
            obj = getattr(mod, attr, None)
            if obj is None:
                continue
            retriever = obj() if callable(obj) else obj
            return retriever.invoke(claim)
        except Exception:
            continue
    raise RuntimeError("RAG 검색기를 찾지 못함 (rag.pipeline.get_retriever 등)")


def _rag_verify(claim: str) -> dict:
    """②단계: FinShibainu RAG로 학습 내용의 타당성 교차 검증 (Phase 1 자산 재사용).

    RAG를 못 써도 학습은 계속된다 — status='unavailable'로 표시하고 넘어간다.
    """
    try:
        docs = _get_rag_docs(claim)
    except Exception as e:
        return {"status": "unavailable",
                "note": f"자료 검증 생략 (RAG 미연결: {e})", "citations": []}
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
    """⑤단계: 최근 판단로그의 종목 시그널에 규칙을 가상 적용 — 승인 시 무엇이 달라지는가.

    주문 후보(risk_checks)가 아니라 각 사이클의 '종목별 시그널'을 대상으로 평가한다.
    (리밸런싱할 게 없어 주문 후보가 0이어도, 규칙이 어떤 종목에 발동하는지 보여준다.)
    """
    from db.models import DecisionLog
    from strategy.rule_engine import rule_fires

    metric = rule.conditions[0].metric if rule.conditions else None

    with SessionLocal() as s:
        logs = (s.query(DecisionLog).order_by(DecisionLog.id.desc()).limit(20).all())

    # 해당 지표 값이 실제로 있는 가장 최근 사이클을 찾는다
    latest = None
    for d in logs:
        syms = (d.signals or {}).get("symbols", {}) or {}
        if any(m.get(metric) is not None for m in syms.values()):
            latest = d
            break

    if latest is None:
        return {
            "window": "최근 판단로그", "examined": 0, "affected": 0, "no_data": True,
            "summary": (f"최근 판단 기록에 '{metric}' 지표 값이 없어 미리보기를 계산할 수 "
                        "없습니다. 사이클을 실행하면 지표가 채워집니다."),
        }

    syms = (latest.signals or {}).get("symbols", {}) or {}
    examined = affected = 0
    fired = []
    for sym, m in syms.items():
        if m.get(metric) is None:
            continue
        examined += 1
        if rule_fires(rule, m):
            affected += 1
            fired.append(sym)

    verb = {"entry_filter": "매수 제외 대상", "exit_trigger": "매도 트리거 발동",
            "position_limit": "비중 상한 적용", "veto": "전체 정지 조건"}.get(
        rule.rule_type, "영향")

    return {
        "window": f"최근 사이클(v{latest.strategy_version})의 관측 종목",
        "examined": examined, "affected": affected, "fired_symbols": fired,
        "summary": (
            f"'{metric}' 값이 있는 종목 {examined}개 중 {affected}개가 이 규칙의 {verb}입니다"
            + (f" ({', '.join(fired)})" if fired else "") + "."
            if examined else "평가 가능한 종목이 없습니다."),
    }


def _rule_feedback(draft: "DraftedRule", metric_desc: str) -> dict:
    """규칙의 실전 실용성에 대한 LLM 조언. 실패해도 학습은 계속(빈 피드백)."""
    try:
        fb: RuleFeedback = _llm().with_structured_output(
            RuleFeedback, method="json_schema", strict=True
        ).invoke([
            ("system",
             "너는 퀀트 전략 리뷰어다. 제안된 매매 규칙이 '실전에서 실용적인지'만 "
             "간단히 평가하라. 규칙을 막는 것이 아니라 조언하는 역할이다.\n"
             "예: 'PER 3 이하만 매수' → impractical, '한국 시장에서 PER 3 이하 종목은 "
             "거의 없어 매수 기회가 사실상 사라집니다.'\n"
             "예: 'PER 30 초과 매수 제외' → good, '고평가 회피의 합리적 기준입니다.'\n"
             "한국어로, 한두 문장으로 답하라."),
            ("user",
             f"규칙: {draft.name}\n"
             f"조건: {draft.metric} {draft.operator} {draft.value}\n"
             f"유형: {draft.rule_type}\n동작: {draft.explanation}\n\n"
             f"[참고 — 지표 설명]\n{metric_desc}"),
        ])
        return fb.model_dump()
    except Exception:
        return {"practicality": "unknown", "comment": ""}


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
             "exit_trigger면 sell_scope를 full 또는 half로 지정하라. "
             "position_limit이면 max_weight_pct에 상한 비중을 넣어라. "
             "그 외에는 기본값을 유지하라."),
            ("user", f"사용자 지식: {extracted.claim}\n원문: {message}"),
        ])
    except Exception as e:
        return {"ok": False, "error": f"규칙 변환 실패: {e}"}

    # ── 코드 검증: 화이트리스트 + 수치 범위 ──
    rule = StrategyRule(
        name=draft.name, rule_type=draft.rule_type,
        conditions=[{"metric": draft.metric, "operator": draft.operator,
                     "value": draft.value}],
        action_params=draft.to_action_params(),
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

    # ── LLM 실용성 피드백 (막지 않고 조언만) ──
    feedback = _rule_feedback(draft, metric_desc)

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
            evidence={"llm_feedback": feedback},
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
            "feedback": feedback,
            "conflicts": conflicts, "impact": impact,
            "active_rule_count": active_count,
            "warning": ("활성 규칙이 10개에 도달했습니다 — 승인하려면 기존 규칙을 "
                        "먼저 은퇴시키세요." if active_count >= 10 else None)}


def refine_proposal(proposal_id: int, instruction: str,
                    conversation_id: Optional[str] = None) -> dict:
    """기존 규칙 제안을 대화로 수정 — 기존 제안을 폐기하고 개선된 제안을 새로 만든다.

    instruction 예: "이격도 5 이상으로 바꿔줘", "전량 매도로 바꿔줘",
                     "조건을 더 엄격하게" 등.
    원 제안의 user_statement + 수정 지시를 합쳐 재변환한다.
    """
    with SessionLocal() as s:
        prev = s.get(StrategyProposal, proposal_id)
        if not prev or prev.status != "pending":
            return {"ok": False, "error": "수정할 pending 제안이 아닙니다"}
        if prev.kind != "rule_add":
            return {"ok": False, "error": "규칙 제안만 수정할 수 있습니다"}
        original_statement = prev.user_statement or prev.title
        prev_rule = (prev.payload or {}).get("rule", {})

    # 원 규칙 + 수정 지시를 함께 전달해 재생성
    combined = (f"[원래 규칙 의도]\n{original_statement}\n\n"
                f"[현재 규칙 초안]\n{prev_rule}\n\n"
                f"[사용자의 수정 요청]\n{instruction}\n\n"
                f"위 수정 요청을 반영한 최종 규칙을 만들어라.")

    result = learn_from_message(combined, conversation_id)

    # 성공적으로 새 제안이 생기면 기존 제안은 'superseded'로 정리
    if result.get("ok"):
        with SessionLocal() as s:
            prev = s.get(StrategyProposal, proposal_id)
            if prev and prev.status == "pending":
                prev.status = "superseded"
                prev.decision_note = f"수정됨 → 제안 #{result['proposal_id']}"
                s.commit()
        result["refined_from"] = proposal_id
    return result
