"""대시보드용 포트폴리오 API."""
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/portfolio", tags=["portfolio"])


def _broker():
    try:
        from brokers.factory import get_order_broker
        return get_order_broker()
    except ImportError:
        from brokers.factory import get_broker
        return get_broker()


@router.get("/holdings")
def holdings():
    try:
        return [p.to_dict() for p in _broker().get_balance()]
    except Exception as e:
        raise HTTPException(502, f"잔고 조회 실패: {e}")


@router.get("/summary")
def summary():
    try:
        pos = _broker().get_balance()
    except Exception as e:
        raise HTTPException(502, f"잔고 조회 실패: {e}")
    stock_value = sum(p.quantity * p.current_price for p in pos)
    cash = 5_000_000.0   # TODO(Step 1): 예수금 TR 연동
    total = stock_value + cash
    return {"total_asset": total, "cash": cash, "stock_value": stock_value,
            "holdings_count": len(pos),
            "weights": [{"symbol": p.symbol, "name": p.name,
                         "weight_pct": round(p.quantity * p.current_price / total * 100, 2)}
                        for p in pos] if total else []}
