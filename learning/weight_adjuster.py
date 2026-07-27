"""대화형 목표비중 조정 — "삼성전자 40%로 올려줘" → 목표비중 변경 제안(pending).

기존 종목 발굴(discovery)이 '새 종목 편입'을 제안한다면, 이 모듈은
'기존 종목 비중 조정'을 담당한다. 둘 다 target_change 제안으로 통일되어
같은 승인 큐/적용기(applier)를 쓴다.
"""
from typing import Optional

from pydantic import BaseModel, Field

from db.database import SessionLocal
from db.models import Strategy, StockMaster, StrategyProposal


class WeightChange(BaseModel):
    is_weight_request: bool = Field(description="목표비중 조정 요청이 맞는가")
    symbol: str = Field(description="대상 종목코드 6자리 (이름이면 코드로 변환)")
    new_weight_pct: float = Field(ge=0, le=60, description="새 목표비중(%), 0이면 전량 제외")
    reasoning: str = Field(description="사용자 요청 요약")


def _llm():
    from langchain_openai import ChatOpenAI
    from config import settings
    return ChatOpenAI(model=settings.MAIN_MODEL, temperature=0)


def adjust_weight_from_message(message: str,
                               conversation_id: Optional[str] = None) -> dict:
    # 종목명→코드 매핑 힌트 (현재 목표 종목 + 마스터 일부)
    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        if not strat:
            return {"ok": False, "error": "활성 전략 없음"}
        current = dict(strat.targets or {})
        masters = {r.symbol: r.name for r in
                   s.query(StockMaster).filter_by(is_tradable=True).limit(3000).all()}

    name_hint = "\n".join(f"{code}={name}" for code, name in
                          list(masters.items())[:0])  # 대량이므로 LLM엔 안 넘김

    try:
        parsed: WeightChange = _llm().with_structured_output(
            WeightChange, method="json_schema", strict=True
        ).invoke([
            ("system",
             "사용자 발화가 '기존 보유/목표 종목의 비중을 조정'하려는 요청인지 판단하라.\n"
             f"현재 목표비중: {current}\n"
             "종목명이 언급되면 6자리 종목코드로 변환하라 (삼성전자=005930, "
             "SK하이닉스=000660, 현대차=005380 등 대표 종목은 알고 있어야 함).\n"
             "비중 조정 요청이 아니면 is_weight_request=false."),
            ("user", message),
        ])
    except Exception as e:
        return {"ok": False, "error": f"파싱 실패: {e}"}

    if not parsed.is_weight_request:
        return {"ok": False, "reason": "not_weight_request",
                "message": "목표비중 조정 요청으로 인식되지 않았습니다."}

    # 종목코드 검증 (화이트리스트)
    if parsed.symbol not in masters:
        return {"ok": False, "reason": "unknown_symbol",
                "message": f"종목코드 {parsed.symbol}을(를) 종목 마스터에서 찾지 못했습니다."}

    after = dict(current)
    if parsed.new_weight_pct <= 0:
        after.pop(parsed.symbol, None)
    else:
        after[parsed.symbol] = round(parsed.new_weight_pct, 1)

    total = sum(after.values())
    name = masters.get(parsed.symbol, parsed.symbol)

    with SessionLocal() as s:
        prop = StrategyProposal(
            kind="target_change",
            title=f"목표비중 조정: {name} {current.get(parsed.symbol, 0)}% → {parsed.new_weight_pct}%",
            payload={"targets_after": after,
                     "picks": [{"symbol": parsed.symbol,
                                "proposed_weight_pct": parsed.new_weight_pct}]},
            rationale=parsed.reasoning,
            counter_evidence="사용자 직접 요청 — 시장 근거는 별도 확인 필요",
            impact_preview={"before": current, "after": after,
                            "total_stock_pct": round(total, 1),
                            "cash_pct_after": round(100 - total, 1),
                            "warning": ("주식 비중 합계 90% 초과 — 현금 여력 확인"
                                        if total > 90 else None)},
            source="chat", source_conversation_id=conversation_id,
            user_statement=message,
        )
        s.add(prop)
        s.commit()
        pid = prop.id

    return {"ok": True, "proposal_id": pid, "symbol": parsed.symbol, "name": name,
            "new_weight": parsed.new_weight_pct,
            "total_stock_pct": round(total, 1)}
