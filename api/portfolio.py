"""대시보드용 포트폴리오 API.

잔고 조회를 짧게 캐싱하여 (1) KIS rate limit 회피, (2) /summary와 /holdings의
중복 호출 제거. 대시보드가 두 엔드포인트를 병렬 호출해도 KIS는 1회만 부른다.
"""
import time

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/portfolio", tags=["portfolio"])

# 잔고 캐시 (프로세스 메모리) — 대시보드 폴링 간격보다 짧게
_CACHE: dict = {"data": None, "ts": 0.0}
_TTL = 5.0   # 초


def _broker():
    try:
        from brokers.factory import get_order_broker
        return get_order_broker()
    except ImportError:
        from brokers.factory import get_broker
        return get_broker()


def _get_positions():
    """캐시가 유효하면 재사용, 아니면 KIS 조회 후 갱신."""
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["ts"] < _TTL:
        return _CACHE["data"]
    try:
        pos = _broker().get_balance()
    except Exception as e:
        raise HTTPException(502, f"잔고 조회 실패: {e}")
    _CACHE["data"], _CACHE["ts"] = pos, now
    return pos


def _get_cash() -> float:
    """실제 예수금 (Step 4의 cash 모듈 재사용). 실패 시 0으로 처리."""
    try:
        from brokers.cash import get_cash_balance
        return get_cash_balance()
    except Exception:
        return 0.0


@router.get("/holdings")
def holdings():
    return [p.to_dict() for p in _get_positions()]


@router.get("/summary")
def summary():
    pos = _get_positions()
    stock_value = sum(p.quantity * p.current_price for p in pos)
    cash = _get_cash()
    total = stock_value + cash
    return {
        "total_asset": total,
        "cash": cash,
        "stock_value": stock_value,
        "holdings_count": len(pos),
        "weights": [
            {
                "symbol": p.symbol,
                "name": p.name,
                "weight_pct": round(p.quantity * p.current_price / total * 100, 2),
            }
            for p in pos
        ] if total else [],
    }