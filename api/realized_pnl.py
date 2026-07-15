"""실현손익 계산 — 체결된 매도(SELL)에 대해 FIFO로 매입원가를 매칭해 확정손익 산출.

미실현손익(현재 보유분 평가)과 별개로, '이미 팔아서 확정된 이익/손실'을 계산한다.
체결(filled/simulated) 상태의 trade_logs만 사용한다.
"""
from collections import defaultdict, deque

from db.models import TradeLog

FILLED_STATUSES = ("filled", "partial", "simulated")


def compute_realized_pnl(session) -> dict:
    """반환: {total_realized, by_symbol: {symbol: {realized, sells, ...}}}"""
    rows = (session.query(TradeLog)
                   .filter(TradeLog.status.in_(FILLED_STATUSES))
                   .order_by(TradeLog.id).all())

    # 종목별 매수 로트 큐 (FIFO)
    lots: dict[str, deque] = defaultdict(deque)
    realized: dict[str, float] = defaultdict(float)
    sell_count: dict[str, int] = defaultdict(int)

    for t in rows:
        qty = t.filled_qty or t.qty
        price = float(t.filled_price) if t.filled_price else None
        if not qty or price is None:
            continue

        if t.side == "BUY":
            lots[t.symbol].append([qty, price])       # [남은수량, 매입가]
        elif t.side == "SELL":
            sell_count[t.symbol] += 1
            remaining = qty
            while remaining > 0 and lots[t.symbol]:
                lot = lots[t.symbol][0]
                matched = min(remaining, lot[0])
                realized[t.symbol] += (price - lot[1]) * matched   # (매도가-매입가)×수량
                lot[0] -= matched
                remaining -= matched
                if lot[0] == 0:
                    lots[t.symbol].popleft()
            # 매입 기록 없는 매도(공매도/데이터 누락)는 손익 계산 제외

    by_symbol = {
        sym: {"realized": round(realized[sym]), "sells": sell_count[sym]}
        for sym in sell_count if realized.get(sym)
    }
    return {"total_realized": round(sum(realized.values())),
            "by_symbol": by_symbol}
