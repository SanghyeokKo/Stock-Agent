"""체결 관리 — 주문 후 체결 확인(폴링) + 미체결 지정가 자동 취소.

주문 실행(order_executor)이 '주문을 내는' 유일한 경로이듯,
체결 확인/취소는 이 모듈이 담당한다. 둘 다 execution/ 안에 격리.

KIS TR:
- 일별 주문체결 조회: VTTC8001R (/uapi/domestic-stock/v1/trading/inquire-daily-ccld)
- 주문 정정취소: VTTC0803U (/uapi/domestic-stock/v1/trading/order-rvsecncl)
  → 미체결 잔량 취소 (RVSE_CNCL_DVSN_CD='02'=취소)

★ 모의투자 계좌의 제약 (실측 확인, 2026-08-11)
  VTTC8001R은 모의투자에서 **주문 단위 명세(output1)를 돌려주지 않는다.**
  어떤 파라미터 조합으로도 output1은 비어 있고, 합계(output2)만 채워진다.
  또한 output2는 날짜·종목(PDNO)·매매구분(SLL_BUY_DVSN_CD)으로만 좁혀지고
  주문번호(ODNO)로는 좁혀지지 않는다.
  → 따라서 대조 단위는 주문번호가 아니라 (주문일, 종목, 매매구분) 버킷이며,
    한 버킷 안에서 귀속이 유일하게 결정될 때만 상태를 확정한다.
    확정하지 못하면 'unconfirmed'로 올려 사람이 보게 한다. (원칙 3)
  ※ 미체결 조회(VTTC8036R)는 모의투자 미지원이라 대안이 되지 못한다.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import requests

from db.database import SessionLocal
from db.models import TradeLog
from execution.fill_utils import (BROKER_KNOWN_STATUSES, SIDE_CODE,
                                  STALE_MINUTES, bucket_key, classify_fill,
                                  is_stale, order_date_kst,
                                  parse_daily_ccld_summary, resolve_bucket,
                                  should_escalate)

# 체결 확인이 필요한 상태 — unconfirmed는 확정될 때까지 계속 재시도한다.
OPEN_STATUSES = ("submitted", "partial", "unconfirmed")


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
    """아직 체결 확정 안 된 주문들.

    broker_order_id 가 없어도 포함한다 — 주문 전송 중 타임아웃이 나면
    주문번호를 못 받은 채 브로커에는 주문이 살아 있을 수 있기 때문이다.
    """
    return (s.query(TradeLog)
             .filter(TradeLog.status.in_(OPEN_STATUSES))
             .order_by(TradeLog.id)
             .all())


def _bucket_peers(s, log):
    """같은 (주문일, 종목, 매매구분) 버킷에 속한 시스템 기록 전부.

    브로커 합계에는 이미 체결 처리된 주문도 포함되므로, 합계를 대조하려면
    열린 주문만이 아니라 그날 그 종목의 기록을 모두 넣어야 한다.
    """
    day = order_date_kst(log.created_at)
    start = datetime.strptime(day, "%Y%m%d").replace(
        tzinfo=timezone(timedelta(hours=9)))
    rows = (s.query(TradeLog)
             .filter(TradeLog.symbol == log.symbol)
             .filter(TradeLog.side == log.side)
             .filter(TradeLog.status.in_(BROKER_KNOWN_STATUSES))
             .filter(TradeLog.created_at >= start)
             .filter(TradeLog.created_at < start + timedelta(days=1))
             .all())
    return [r for r in rows if order_date_kst(r.created_at) == day]


QUERY_RETRIES = 3          # 조회는 멱등이므로 재시도해도 안전 (주문은 절대 재시도 금지)


def _query_bucket_summary(broker, day: str, symbol: str, side: str) -> dict | None:
    """(주문일, 종목, 매매구분)의 브로커 체결 합계 조회.

    KIS 모의투자는 read timeout이 잦다. 조회 실패를 '미체결'로 오해하면
    안 되므로, 몇 번 다시 시도하고 그래도 안 되면 예외를 올려
    호출자가 'unconfirmed'로 남기게 한다.
    """
    last = None
    for attempt in range(QUERY_RETRIES):
        try:
            return _query_bucket_summary_once(broker, day, symbol, side)
        except (requests.Timeout, requests.ConnectionError) as e:
            last = e
    raise RuntimeError(f"체결 조회 {QUERY_RETRIES}회 모두 실패: {last}")


def _query_bucket_summary_once(broker, day: str, symbol: str, side: str):
    from config import settings
    body = broker._get(
        "/uapi/domestic-stock/v1/trading/inquire-daily-ccld",
        tr_id="VTTC8001R",
        params={
            "CANO": settings.KIS_ACCOUNT_NO, "ACNT_PRDT_CD": settings.KIS_ACCOUNT_PRDT,
            # ★ '오늘'이 아니라 '그 주문이 접수된 날'로 조회한다
            "INQR_STRT_DT": day, "INQR_END_DT": day,
            "SLL_BUY_DVSN_CD": SIDE_CODE.get(side, "00"),
            "INQR_DVSN": "00", "PDNO": symbol,
            "CCLD_DVSN": "00", "ORD_GNO_BRNO": "", "ODNO": "",
            "INQR_DVSN_3": "00", "INQR_DVSN_1": "",
            "CTX_AREA_FK100": "", "CTX_AREA_NK100": "",
        },
    )
    summary = parse_daily_ccld_summary(body.get("output2"))
    # 실전 계좌는 output1(주문 단위 명세)을 주므로, 있으면 그쪽이 더 정확하다.
    return summary, (body.get("output1") or [])


def _fill_from_output1(rows, order_id: str) -> dict | None:
    """실전 계좌 경로 — 주문번호 단위 명세가 오면 그대로 쓴다."""
    if not order_id:
        return None
    for row in rows:
        if str(row.get("odno") or "").lstrip("0") == str(order_id).lstrip("0"):
            filled = int(float(row.get("tot_ccld_qty") or 0))
            remain = int(float(row.get("rmn_qty") or 0))
            price = float(row.get("avg_prvs") or 0) or None
            return {"filled_qty": filled, "remain_qty": remain,
                    "filled_price": price}
    return None


def _note(log, text: str):
    """동기화 결과를 주문 기록에 남긴다 — 로그로만 흘려보내지 않는다."""
    raw = dict(log.raw_response or {})
    raw["sync_note"] = text
    raw["sync_at"] = _now().isoformat()
    log.raw_response = raw


def reconcile_fills(cancel_stale: bool = True) -> dict:
    """열린 주문들의 체결 상태를 갱신하고, 오래된 미체결은 취소한다.

    반환: {checked, filled, partial, canceled, still_open, unconfirmed, errors}
    """
    broker = _order_broker()
    is_real = hasattr(broker, "_get")
    stats = {"checked": 0, "filled": 0, "partial": 0, "canceled": 0,
             "still_open": 0, "unconfirmed": 0, "errors": []}

    with SessionLocal() as s:
        orders = _open_orders(s)

        # ── 버킷 단위로 묶어 조회 (같은 날·종목·구분은 한 번만 조회) ──
        buckets: dict[tuple, list] = defaultdict(list)
        for log in orders:
            stats["checked"] += 1
            if not is_real or str(log.broker_order_id or "").startswith("MOCK"):
                log.status = "filled"                 # mock 주문: 즉시 체결로 간주
                log.filled_qty = log.qty
                log.last_checked_at = _now()
                stats["filled"] += 1
                continue
            buckets[bucket_key(log.created_at, log.symbol, log.side)].append(log)

        for (day, symbol, side), logs in buckets.items():
            try:
                summary, rows1 = _query_bucket_summary(broker, day, symbol, side)
            except Exception as e:
                # 조회가 계속 실패하면 '접수'로 굳는다 → 주문일이 지나면 올린다
                for log in logs:
                    _escalate(log, f"브로커 조회 실패: {e}", stats)
                continue

            peers = _bucket_peers(s, logs[0])
            resolution = resolve_bucket(
                [{"id": p.id, "qty": p.qty} for p in peers], summary)

            for log in logs:
                log.last_checked_at = _now()

                fill = _fill_from_output1(rows1, log.broker_order_id)
                source = "output1(주문단위)"
                if fill is None:
                    if not resolution["resolved"]:
                        _escalate(log, resolution["reason"], stats)
                        continue
                    fill = resolution["fills"].get(log.id)
                    source = f"output2(합계·{resolution['reason']})"
                    if fill is None:
                        _escalate(log, "버킷 대조 결과에 이 주문이 없음", stats)
                        continue

                _apply_fill(broker, log, fill, source, cancel_stale, s, stats)

        s.commit()
    return stats


def _apply_fill(broker, log, fill, source, cancel_stale, s, stats):
    log.filled_qty = fill["filled_qty"]
    if fill["filled_price"]:
        log.filled_price = fill["filled_price"]

    state = classify_fill(fill["filled_qty"], fill["remain_qty"])
    if state == "filled":
        log.status = "filled"
        stats["filled"] += 1
        _note(log, f"체결 확정 {fill['filled_qty']}주 — {source}")
        return

    if state == "partial":
        log.status = "partial"
        stats["partial"] += 1
        _note(log, f"부분체결 {fill['filled_qty']}/{log.qty}주 — {source}")
    else:
        _note(log, f"미체결 확인 — {source}")

    if cancel_stale and _is_stale(log):
        _try_cancel(broker, log, s, stats)
    elif state != "partial":
        stats["still_open"] += 1


def _escalate(log, reason: str, stats):
    """체결 여부를 확정하지 못한 주문 — '접수'로 방치하지 않고 올린다."""
    if should_escalate(log.created_at) and log.status != "unconfirmed":
        log.status = "unconfirmed"
    if log.status == "unconfirmed":
        stats["unconfirmed"] += 1
    else:
        stats["still_open"] += 1
    stats["errors"].append(f"확인불가 {log.broker_order_id or log.id}({log.symbol}): {reason}")
    _note(log, f"체결 확인 불가: {reason}")


def _cancel_order(broker, log: TradeLog) -> dict:
    """미체결 잔량 취소 (정정취소 TR)."""
    from config import settings
    if not log.broker_order_id:
        raise RuntimeError("주문번호 없음 — 취소 불가 (수동 확인 필요)")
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


def _is_stale(log: TradeLog) -> bool:
    return is_stale(log.created_at, _now(), STALE_MINUTES)


def _try_cancel(broker, log, s, stats):
    try:
        _cancel_order(broker, log)
        log.status = "expired_canceled"
        stats["canceled"] += 1
        _note(log, "미체결 잔량 취소 완료")
    except Exception as e:
        stats["errors"].append(f"취소실패 {log.broker_order_id or log.id}: {e}")
        stats["still_open"] += 1
        _note(log, f"취소 실패: {e}")
