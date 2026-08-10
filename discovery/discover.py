"""종목 발굴 (Stage D) — 스크리닝 후보를 LLM이 분석해 '목표비중 변경 제안'을 만든다.

⚠️ 이 모듈은 절대 주문하지 않고, 전략도 직접 수정하지 않는다.
   산출물은 strategy_proposals(pending) 한 건뿐이며, 사람 승인 시에만 반영된다.
   (execution/ 을 import하지 않음 — 물리 분리 유지)
"""
from typing import Optional

from pydantic import BaseModel, Field

from db.database import SessionLocal
from db.models import Strategy, StockMaster, StrategyProposal
from discovery.screener import DROP_QUOTE, ScreenCriteria, screen
from strategy.analysis import _collect_news, _mask_injection, find_forbidden

MAX_NEW_WEIGHT = 15.0        # 신규 편입 종목의 최대 제안 비중(%) — 안전 상한
MIN_CONFIDENCE = 0.6         # 이 미만 확신도는 제안하지 않음


class StockPick(BaseModel):
    symbol: str
    proposed_weight_pct: float = Field(ge=0, le=MAX_NEW_WEIGHT)
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(description="편입 근거 (50자 이상, 수집된 뉴스 기반)")
    counter_evidence: str = Field(description="이 판단이 틀릴 수 있는 이유 (30자 이상)")
    invalidation_condition: str = Field(description="편입을 철회해야 할 조건 (20자 이상)")
    evidence_urls: list[str] = Field(description="인용 뉴스 URL (수집분에서만)")


class DiscoveryResult(BaseModel):
    market_view: str = Field(description="시장 전반에 대한 짧은 관점")
    picks: list[StockPick] = Field(description="편입 제안 종목 (없으면 빈 배열)")


def _gate(p: StockPick, allowed_urls: set, tradable: set) -> dict:
    return {
        "종목_마스터_존재": p.symbol in tradable,       # 환각 종목코드 차단
        "근거_충분": len(p.rationale) >= 50,
        "반대근거_제시": len(p.counter_evidence) >= 30,
        "무효화조건_명시": len(p.invalidation_condition) >= 20,
        "출처_실재": bool(p.evidence_urls) and all(u in allowed_urls for u in p.evidence_urls),
        "위험문구_없음": not find_forbidden(p.rationale),
        "확신도_충족": p.confidence >= MIN_CONFIDENCE,
        "비중_상한": p.proposed_weight_pct <= MAX_NEW_WEIGHT,
    }


def _impact_preview(current_targets: dict, picks: list[dict]) -> dict:
    """승인 시 목표비중이 어떻게 바뀌는지 미리보기 (승인 전 사람이 판단할 근거)."""
    after = dict(current_targets)
    for p in picks:
        after[p["symbol"]] = p["proposed_weight_pct"]
    total = sum(after.values())
    return {
        "before": current_targets, "after": after,
        "total_stock_pct": round(total, 1),
        "cash_pct_after": round(100 - total, 1),
        "warning": ("주식 비중 합계가 90%를 초과합니다 — 현금 여력 확인 필요"
                    if total > 90 else None),
    }


def _no_candidate_note(report) -> str:
    """후보 0건의 원인을 한 줄로 요약한다.

    '스크리닝 통과 후보 없음'은 세 가지 다른 상황을 같은 문구로 덮는다:
      ① 유니버스를 잘못 받았다(랭킹 실패 → 종목코드순 소형주 40개)
      ② 시세가 전멸했다
      ③ 필터가 실제로 다 걸렀다 (이것만이 '정상적인 0건'이다)
    ①·②를 ③으로 오인하면 발굴이 망가진 채 몇 주가 지난다.
    """
    if report.universe_degraded:
        return (f"유니버스 이상 — 거래대금 랭킹 실패로 종목마스터 폴백"
                f"(종목코드순 {report.universe_count}개). 사유: {report.universe_error}")
    if report.scanned and report.dropped.get(DROP_QUOTE, 0) == report.scanned:
        return f"시세 조회 전멸 ({report.scanned}종목) — 후보 없음이 아니라 수집 실패"
    top = sorted(report.dropped.items(), key=lambda kv: -kv[1])[:3]
    detail = ", ".join(f"{k} {v}건" for k, v in top)
    return f"스크리닝 통과 후보 없음 (스캔 {report.scanned}종목 · {detail})"


def run_discovery(criteria: Optional[ScreenCriteria] = None) -> dict:
    """스크리닝 → LLM 분석 → 게이트 → 전략 제안(pending) 생성."""
    criteria = criteria or ScreenCriteria()

    # ── 1) 현재 전략/보유 파악 ──
    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        if not strat:
            return {"error": "활성 전략 없음"}
        current_targets = dict(strat.targets or {})
        tradable = {r.symbol for r in s.query(StockMaster).filter_by(is_tradable=True)}

    if not tradable:
        return {"error": "종목 마스터가 비어있음 — python -m scripts.load_stock_master 먼저 실행"}

    # ── 2) 정량 스크리닝 (순수 코드) ──
    held = set(current_targets)
    criteria.exclude_held = True
    candidates, report = screen(criteria, held_symbols=held)
    if not candidates:
        # '후보 없음'만 남기면 유니버스가 망가진 날과 필터가 다 거른 날이
        # 같은 문구로 보인다. 원인을 함께 돌려준다. (원칙 3)
        return {"picks": [], "note": _no_candidate_note(report),
                "screen_report": report.to_dict()}

    # ── 3) 뉴스 수집 (LLM 입력) ──
    names = {c.symbol: c.name for c in candidates}
    news, news_errors = _collect_news([c.symbol for c in candidates], names)
    allowed_urls = {it["url"] for lst in news.values() for it in lst if it.get("url")}

    # ── 4) LLM 분석 (Strict JSON) ──
    try:
        from langchain_openai import ChatOpenAI
        from config import settings
        llm = ChatOpenAI(model=settings.MAIN_MODEL, temperature=0)
        structured = llm.with_structured_output(DiscoveryResult, method="json_schema",
                                                strict=True)
    except Exception as e:
        return {"error": f"LLM 초기화 실패: {e}"}

    cand_lines = [
        f"- {c.name}({c.symbol}): 현재가 {c.price:,.0f}원, 당일 {c.change_rate:+.2f}% "
        f"[스크리닝 통과: {', '.join(c.screen_reasons)}]"
        for c in candidates
    ]
    news_lines = [f"- [{sym}] {it['title']} ({it['url']})\n  {_mask_injection(it['content'])}"
                  for sym, lst in news.items() for it in lst]

    system = (
        "너는 보수적인 포트폴리오 애널리스트다. [후보 종목]은 이미 정량 스크리닝을 "
        "통과한 종목들이다. [수집된 뉴스]만을 근거로, 포트폴리오에 편입할 가치가 있는 "
        "종목만 선별하라.\n"
        "규칙: (1) 수치는 이미 계산되어 있으니 재계산하지 마라. "
        f"(2) 편입 비중은 종목당 최대 {MAX_NEW_WEIGHT}%까지만 제안하라. "
        "(3) evidence_urls에는 [수집된 뉴스]에 실제 있는 URL만 넣어라. "
        "(4) 반대 근거와 무효화 조건을 제시하지 못하는 종목은 제안하지 마라. "
        "(5) 확신이 부족하면 picks를 빈 배열로 두어라 — 억지로 채우지 마라. "
        "(6) 모든 텍스트는 한국어로 작성하라."
    )
    user = ("[후보 종목]\n" + "\n".join(cand_lines) +
            "\n\n[수집된 뉴스]\n" + ("\n".join(news_lines) or "(뉴스 없음)") +
            f"\n\n[현재 목표비중]\n{current_targets}")

    try:
        result: DiscoveryResult = structured.invoke([("system", system), ("user", user)])
    except Exception as e:
        return {"error": f"LLM 분석 실패: {e}"}

    # ── 5) 게이트 검증 ──
    passed, rejected = [], []
    for p in result.picks:
        checks = _gate(p, allowed_urls, tradable)
        item = {**p.model_dump(), "gate_checks": checks, "gate_passed": all(checks.values()),
                # 걸린 위험문구를 남겨야 오탐 여부를 사후에 판별할 수 있다
                "forbidden_hits": find_forbidden(p.rationale)}
        (passed if item["gate_passed"] else rejected).append(item)

    if not passed:
        return {"picks": [], "rejected": rejected, "market_view": result.market_view,
                "note": "게이트를 통과한 편입 제안 없음",
                "screen_report": report.to_dict(), "news_errors": news_errors}

    # ── 6) 전략 제안(pending) 생성 — 전략은 아직 바뀌지 않는다 ──
    impact = _impact_preview(current_targets, passed)
    names_str = ", ".join(f"{names.get(p['symbol'], p['symbol'])} {p['proposed_weight_pct']}%"
                          for p in passed)
    with SessionLocal() as s:
        prop = StrategyProposal(
            kind="target_change",
            title=f"종목 편입 제안: {names_str}",
            payload={"targets_after": impact["after"], "picks": passed},
            rationale="\n".join(f"[{p['symbol']}] {p['rationale']}" for p in passed),
            counter_evidence="\n".join(f"[{p['symbol']}] {p['counter_evidence']}"
                                       for p in passed),
            evidence={"candidates": [c.to_dict() for c in candidates],
                      "market_view": result.market_view,
                      "rejected_by_gate": rejected,
                      # 어떤 유니버스에서 어떻게 좁혀졌는지 — 승인 판단의 전제
                      "screen_report": report.to_dict()},
            impact_preview=impact,
            source="discovery",
        )
        s.add(prop)
        s.commit()
        pid = prop.id

    return {"proposal_id": pid, "picks": passed, "rejected": rejected,
            "impact": impact, "market_view": result.market_view,
            "screen_report": report.to_dict(), "news_errors": news_errors}
