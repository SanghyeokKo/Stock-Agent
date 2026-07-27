"""예수금 조회 — KIS 잔고 TR(VTTC8434R)의 output2에서 주문가능현금 추출.

핵심: '주문가능현금(ord_psbl_cash)'을 최우선으로 쓴다.
      dnca_tot_amt(예수금총액)는 매수 전 원금이라 매수해도 안 줄어드는 것처럼 보인다.
      → 반드시 주문가능금액 계열 필드를 먼저 시도해야 실제 잔여현금이 나온다.
"""
import os

from config import settings


def _resolve_broker():
    """프로젝트에 있는 팩토리 함수를 유연하게 찾는다."""
    from brokers import factory
    for name in ("get_order_broker", "get_broker"):
        fn = getattr(factory, name, None)
        if fn:
            return fn()
    raise RuntimeError("brokers.factory에 get_broker/get_order_broker가 없음")


def get_cash_balance() -> float:
    """주문 가능 현금. KIS 실패/미연결 시 mock 값."""
    broker = _resolve_broker()
    if not hasattr(broker, "_get"):
        return 5_000_000.0

    row = _fetch_balance_row(broker)
    if not row:
        raise RuntimeError("예수금 응답(output2) 없음")

    # 주문가능금액 계열을 최우선 (매수 즉시 반영) → 없으면 D+2 예수금 → 최후 총액
    for key in ("ord_psbl_cash",        # 주문가능현금 (가장 정확)
                "prvs_rcdl_excc_amt",    # 가수도정산금액 (D+2 반영)
                "nxdy_excc_amt",         # 익일정산금액
                "dnca_tot_amt"):         # 예수금총액 (최후 폴백 — 매수 전 원금)
        v = row.get(key)
        if v not in (None, ""):
            return float(v)
    raise RuntimeError(f"예수금 필드를 찾지 못함: {list(row.keys())[:12]}")


def get_account_totals() -> dict:
    """KIS가 계산한 계좌 총계 — 앱과 동일한 값.

    반환: {total_eval, cash, net_asset} (조회 실패 시 None 값들)
    - total_eval: 총평가금액(tot_evlu_amt) = 주식평가 + 예수금 (D+2 정산 반영)
    - net_asset:  순자산금액(nass_amt)
    - cash:       주문가능현금 (get_cash_balance와 동일 우선순위)
    """
    broker = _resolve_broker()
    if not hasattr(broker, "_get"):
        return {"total_eval": None, "cash": 5_000_000.0, "net_asset": None}

    row = _fetch_balance_row(broker)
    if not row:
        return {"total_eval": None, "cash": None, "net_asset": None}

    def _f(key):
        v = row.get(key)
        return float(v) if v not in (None, "") else None

    cash = None
    for key in ("ord_psbl_cash", "prvs_rcdl_excc_amt", "nxdy_excc_amt", "dnca_tot_amt"):
        cash = _f(key)
        if cash is not None:
            break

    return {
        "total_eval": _f("tot_evlu_amt"),   # KIS 총평가금액 (앱과 일치)
        "net_asset": _f("nass_amt"),        # 순자산
        "cash": cash,
    }


def _fetch_balance_row(broker, retries: int = 2, backoff: float = 1.5) -> dict:
    """잔고 TR 조회 — 일시적 5xx는 재시도한다.

    KIS는 부하가 몰리면 500을 반환하는 경우가 있다. 한 번의 일시 오류로
    사이클 전체를 중단시키면 무인 운영이 성립하지 않으므로 짧게 재시도한다.
    (재시도 후에도 실패하면 그때는 중단하는 것이 맞다 — 예수금 없이 판단 금지)
    """
    import time

    last_err = None
    for attempt in range(retries + 1):
        try:
            body = broker._get(
                "/uapi/domestic-stock/v1/trading/inquire-balance",
                tr_id="VTTC8434R",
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
            return rows[0] if rows else {}
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(backoff * (attempt + 1))   # 1.5s → 3.0s
                continue
    raise last_err


def debug_cash_fields() -> dict:
    """진단용 — 예수금 관련 필드 값을 모두 반환 (어떤 필드를 써야 하는지 확인)."""
    broker = _resolve_broker()
    if not hasattr(broker, "_get"):
        return {"mock": True}
    row = _fetch_balance_row(broker)
    keys = ["ord_psbl_cash", "prvs_rcdl_excc_amt", "nxdy_excc_amt",
            "dnca_tot_amt", "thdt_buy_amt", "thdt_sll_amt",
            "tot_evlu_amt", "nass_amt"]
    return {k: row.get(k) for k in keys}
