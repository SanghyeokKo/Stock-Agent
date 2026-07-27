"""대시보드용 포트폴리오 API.

잔고 조회를 짧게 캐싱 (KIS rate limit 회피 + /summary·/holdings 중복 제거).
총 평가손익과 수익률을 계산해 반환 (원금 대비 손익).
"""
import time

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/portfolio", tags=["portfolio"])

_CACHE: dict = {"data": None, "ts": 0.0}
_TTL = 5.0


def _broker():
    try:
        from brokers.factory import get_order_broker
        return get_order_broker()
    except ImportError:
        from brokers.factory import get_broker
        return get_broker()


def _get_positions():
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
    """주문가능현금(예수금). ord_psbl_cash 우선 → 매수 즉시 반영."""
    try:
        from brokers.cash import get_cash_balance
        return get_cash_balance()
    except Exception:
        return 0.0


def _get_account_totals() -> dict:
    """KIS 계좌 총계 (앱과 동일). 실패 시 빈 dict."""
    try:
        from brokers.cash import get_account_totals
        return get_account_totals()
    except Exception:
        return {}


@router.get("/holdings")
def holdings():
    return [p.to_dict() for p in _get_positions()]


@router.get("/realized")
def realized_detail():
    """주문 로그 기반 실현손익 상세 (종목별). 모의투자는 KIS 손익 TR 미지원."""
    from api.realized_pnl import compute_realized_pnl
    from db.database import SessionLocal
    with SessionLocal() as s:
        return compute_realized_pnl(s)


@router.get("/debug/cash-fields")
def debug_cash_fields():
    """진단용 — KIS 예수금 관련 필드 값 전체 확인.
    ord_psbl_cash(주문가능현금)가 실제 잔여현금과 맞는지 대조한다."""
    from brokers.cash import debug_cash_fields as _dbg
    return _dbg()


@router.get("/summary")
def summary():
    pos = _get_positions()
    totals = _get_account_totals()
    cash = totals.get("cash") or _get_cash()

    stock_value = sum(p.quantity * p.current_price for p in pos)       # 현재 평가액
    cost_basis = sum(p.quantity * p.avg_price for p in pos)            # 매입 원가
    unrealized_pnl = stock_value - cost_basis                         # 평가손익(주식)
    unrealized_pnl_pct = (round(unrealized_pnl / cost_basis * 100, 2)
                          if cost_basis else 0.0)

    # 총자산: KIS 총평가금액(tot_evlu_amt) 우선 → 앱과 동일. 없으면 직접 합산
    kis_total = totals.get("total_eval")
    total = kis_total if kis_total else (stock_value + cash)

    # ── 실현손익: 주문 로그 FIFO (모의투자는 KIS 손익/체결내역 TR 미지원 확정) ──
    realized_total = 0
    realized_by_symbol = {}
    realized_source = "order_log"
    try:
        from api.realized_pnl import compute_realized_pnl
        from db.database import SessionLocal
        with SessionLocal() as s:
            rp = compute_realized_pnl(s)
            realized_total = rp["total_realized"]
            realized_by_symbol = rp["by_symbol"]
    except Exception:
        pass

    total_pnl = unrealized_pnl + realized_total       # 미실현 + 실현

    return {
        "total_asset": total,
        "total_source": "kis" if kis_total else "computed",
        "net_asset": totals.get("net_asset"),
        "cash": cash,
        "stock_value": stock_value,
        "cost_basis": cost_basis,
        "unrealized_pnl": unrealized_pnl,             # 현재 보유분 평가손익 (원)
        "unrealized_pnl_pct": unrealized_pnl_pct,     # 현재 보유분 평가손익률 (%)
        "realized_pnl": realized_total,               # 매도 확정 손익 (원)
        "realized_by_symbol": realized_by_symbol,     # 종목별 실현손익
        "realized_source": realized_source,           # kis_executions | order_log
        "total_pnl": total_pnl,                       # 미실현+실현 합계 (원)
        "holdings_count": len(pos),
        "weights": [
            {"symbol": p.symbol, "name": p.name,
             "weight_pct": round(p.quantity * p.current_price / total * 100, 2)}
            for p in pos
        ] if total else [],
    }
