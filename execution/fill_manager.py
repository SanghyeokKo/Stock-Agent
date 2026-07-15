"""체결 관리 — 주문 후 체결 확인(폴링) + 미체결 지정가 자동 취소.

주문 실행(order_executor)이 '주문을 내는' 유일한 경로이듯,
체결 확인/취소는 이 모듈이 담당한다. 둘 다 execution/ 안에 격리.

KIS TR:
- 일별 주문체결 조회: VTTC8001R (/uapi/domestic-stock/v1/trading/inquire-daily-ccld)
  → 주문번호별 체결수량(tot_ccld_qty) / 잔량(rmn_qty) 확인
- 주문 정정취소: VTTC0803U (/uapi/domestic-stock/v1/trading/order-rvsecncl)
  → 미체결 잔량 취소 (RVSE_CNCL_DVSN_CD='02'=취소)
"""
from datetime import datetime, timedelta, timezone

import requests

from db.database import SessionLocal
from db.models import TradeLog
from execution.fill_utils import STALE_MINUTES, classify_fill, is_stale

def _now():
    return datetime.now(timezone.utc)


def _order_broker():
    try:
        from brokers.factory import get_order_broker
        return get_order_broker()
    except ImportError:
        from brokers.factory import get_broker
        return get_broker()


def _open_orders(s):
    """아직 체결 확정 안 된 주문들 (submitted/partial)."""
    return (s.query(TradeLog)
             .filter(TradeLog.status.in_(["submitted", "partial"]))
             .filter(TradeLog.broker_order_id.isnot(None))
             .all())


def _query_fill(broker, order_id: str, symbol: str) -> dict | None:
    """KIS 일별 체결 조회로 특정 주문의 체결 상태 확인."""
    from config import settings
    today = _now().astimezone(timezone(timedelta(hours=9))).strftime("%Y%m%d")
    body = broker._get(
        "/uapi/domestic-stock/v1/trading/inquire-daily-ccld",
        tr_id="VTTC8001R",
        params={
            "CANO": settings.KIS_ACCOUNT_NO, "ACNT_PRDT_CD": settings.KIS_ACCOUNT_PRDT,
            "INQR_STRT_DT": today, "INQR_END_DT": today,
            "SLL_BUY_DVSN_CD": "00", "INQR_DVSN": "00", "PDNO": symbol,
            "CCLD_DVSN": "00", "ORD_GNO_BRNO": "", "ODNO": order_id,
            "INQR_DVSN_3": "00", "INQR_DVSN_1": "",
            "CTX_AREA_FK100": "", "CTX_AREA_NK100": "",
        },
    )
    for row in (body.get("output1") or []):
        if row.get("odno") == order_id:
            return {
                "filled_qty": int(row.get("tot_ccld_qty") or 0),
                "remain_qty": int(row.get("rmn_qty") or 0),
                "filled_price": float(row.get("avg_prvs") or 0) or None,
                "raw": row,
            }
    return None


def _cancel_order(broker, log: TradeLog) -> dict:
    """미체결 잔량 취소 (정정취소 TR)."""
    from config import settings
    tr_id = "VTTC0803U"
    body = {
        "CANO": settings.KIS_ACCOUNT_NO, "ACNT_PRDT_CD": settings.KIS_ACCOUNT_PRDT,
        "KRX_FWDG_ORD_ORGNO": "", "ORGN_ODNO": log.broker_order_id,
        "ORD_DVSN": "00", "RVSE_CNCL_DVSN_CD": "02",   # 02 = 취소
        "ORD_QTY": "0", "ORD_UNPR": "0", "QTY_ALL_ORD_YN": "Y",  # 잔량 전부 취소
    }
    headers = broker._headers(tr_id)
    resp = requests.post(
        f"{broker.base}/uapi/domestic-stock/v1/trading/order-rvsecncl",
        headers=headers, json=body, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    if data.get("rt_cd") != "0":
        raise RuntimeError(f"취소 실패: {data.get('msg1', data)}")
    return data


def reconcile_fills(cancel_stale: bool = True) -> dict:
    """열린 주문들의 체결 상태를 갱신하고, 오래된 미체결은 취소한다.

    반환: {checked, filled, partial, canceled, still_open, errors}
    """
    broker = _order_broker()
    is_real = hasattr(broker, "_get")
    stats = {"checked": 0, "filled": 0, "partial": 0, "canceled": 0,
             "still_open": 0, "errors": []}

    with SessionLocal() as s:
        orders = _open_orders(s)
        for log in orders:
            stats["checked"] += 1

            # ── mock 주문: 즉시 체결로 간주 ──
            if not is_real or str(log.broker_order_id).startswith("MOCK"):
                log.status = "filled"
                log.filled_qty = log.qty
                log.last_checked_at = _now()
                stats["filled"] += 1
                continue

            try:
                fill = _query_fill(broker, log.broker_order_id, log.symbol)
            except Exception as e:
                stats["errors"].append(f"{log.broker_order_id}: {e}")
                continue

            log.last_checked_at = _now()
            if fill is None:
                stats["still_open"] += 1
                continue

            log.filled_qty = fill["filled_qty"]
            if fill["filled_price"]:
                log.filled_price = fill["filled_price"]

            if fill["remain_qty"] == 0 and fill["filled_qty"] > 0:
                log.status = "filled"
                stats["filled"] += 1
            elif fill["filled_qty"] > 0:
                log.status = "partial"
                stats["partial"] += 1
                # 부분체결 + 오래됨 → 잔량 취소
                if cancel_stale and _is_stale(log):
                    _try_cancel(broker, log, s, stats)
            else:
                # 전혀 미체결 → 오래됐으면 취소
                if cancel_stale and _is_stale(log):
                    _try_cancel(broker, log, s, stats)
                else:
                    stats["still_open"] += 1
        s.commit()
    return stats


def _is_stale(log: TradeLog) -> bool:
    return is_stale(log.created_at, _now(), STALE_MINUTES)


def _try_cancel(broker, log, s, stats):
    try:
        _cancel_order(broker, log)
        log.status = "expired_canceled"
        stats["canceled"] += 1
    except Exception as e:
        stats["errors"].append(f"취소실패 {log.broker_order_id}: {e}")
        stats["still_open"] += 1
