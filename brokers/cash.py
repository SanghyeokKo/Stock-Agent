"""예수금 조회 — KIS 잔고 TR(VTTC8434R)의 output2에서 예수금 추출.

Phase 1 kis.py를 수정하지 않고 duck-typing으로 얹는다 (candles/market과 동일 패턴).
"""
from config import settings


def get_cash_balance() -> float:
    """주문 가능 현금(예수금). KIS 실패/미연결 시 mock 값 반환."""
    try:
        from brokers.factory import get_order_broker
        broker = get_order_broker()
    except ImportError:
        from brokers.factory import get_broker
        broker = get_broker()

    if not hasattr(broker, "_get"):            # mock 브로커
        return 5_000_000.0

    body = broker._get(
        "/uapi/domestic-stock/v1/trading/inquire-balance",
        tr_id="VTTC8434R",                      # 모의투자 (실전: TTTC8434R)
        params={
            "CANO": settings.KIS_ACCOUNT_NO,
            "ACNT_PRDT_CD": settings.KIS_ACCOUNT_PRDT,
            "AFHR_FLPR_YN": "N", "OFL_YN": "", "INQR_DVSN": "02",
            "UNPR_DVSN": "01", "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N", "PRCS_DVSN": "01",
            "CTX_AREA_FK100": "", "CTX_AREA_NK100": "",
        },
    )
    rows = body.get("output2") or []
    if not rows:
        raise RuntimeError("예수금 응답(output2) 없음")
    row = rows[0]
    # 필드 우선순위: 주문가능현금 > 예수금총액 > D+2 예수금
    for key in ("ord_psbl_cash", "dnca_tot_amt", "prvs_rcdl_excc_amt"):
        v = row.get(key)
        if v not in (None, ""):
            return float(v)
    raise RuntimeError(f"예수금 필드를 찾지 못함: {list(row.keys())[:10]}")
