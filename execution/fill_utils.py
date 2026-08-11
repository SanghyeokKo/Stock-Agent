"""체결 관리의 순수 유틸 (DB/네트워크 의존 없음) — 단위 테스트 가능."""
from datetime import datetime, timedelta, timezone

STALE_MINUTES = 10

KST = timezone(timedelta(hours=9))

# KIS SLL_BUY_DVSN_CD — 01=매도 / 02=매수
SIDE_CODE = {"SELL": "01", "BUY": "02"}

# 브로커에 실제로 접수된 주문만 집계 대조 대상. error(주문 거부)·simulated(mock) 제외.
BROKER_KNOWN_STATUSES = ("submitted", "partial", "filled",
                         "unconfirmed", "expired_canceled")


def is_stale(created_at: datetime, now: datetime | None = None,
             stale_minutes: int = STALE_MINUTES) -> bool:
    """주문이 취소 대상이 될 만큼 오래됐는가.

    naive datetime(tz 없음)은 시스템 로컬 시간대로 해석한다.
    (KST를 UTC로 착각하면 9시간 오차로 취소가 지연되는 버그를 방지)
    """
    now = now or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        # naive는 시스템 로컬 시간대의 시각으로 해석 (astimezone이 로컬 tz를 부여)
        created_at = created_at.astimezone()
    return (now - created_at) > timedelta(minutes=stale_minutes)


def classify_fill(filled_qty: int, remain_qty: int) -> str:
    """체결 수량으로 상태 분류."""
    if remain_qty == 0 and filled_qty > 0:
        return "filled"
    if filled_qty > 0:
        return "partial"
    return "open"


def order_date_kst(created_at: datetime) -> str:
    """주문 시각 → KIS 조회용 주문일(KST, YYYYMMDD).

    ★ '오늘' 날짜로 조회하면 전일 이전에 낸 주문은 영원히 조회되지 않는다.
      반드시 '그 주문이 접수된 날'로 조회해야 한다. (실제 발생했던 버그)
    """
    if created_at.tzinfo is None:
        created_at = created_at.astimezone()
    return created_at.astimezone(KST).strftime("%Y%m%d")


def bucket_key(created_at: datetime, symbol: str, side: str) -> tuple:
    """체결 대조의 최소 단위 = (주문일, 종목, 매매구분).

    KIS 모의투자의 일별주문체결조회는 주문 단위 명세(output1)를 주지 않고
    합계(output2)만 준다. 합계는 날짜·종목·매매구분으로만 좁혀지고
    주문번호(ODNO)로는 좁혀지지 않으므로, 이 조합이 대조 가능한 최소 단위다.
    """
    return (order_date_kst(created_at), symbol, side)


def _num(value, default=0.0) -> float:
    """KIS 수치 문자열 방어적 파싱 — 미체결 시 '-nan', '' 등이 올라온다."""
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if parsed != parsed:          # NaN
        return default
    return parsed


def parse_daily_ccld_summary(output2) -> dict | None:
    """일별주문체결조회 output2(합계) 파싱. 형식이 아니면 None."""
    if isinstance(output2, list):
        output2 = output2[0] if output2 else None
    if not isinstance(output2, dict):
        return None
    return {
        "ord_qty": int(_num(output2.get("tot_ord_qty"))),
        "ccld_qty": int(_num(output2.get("tot_ccld_qty"))),
        "avg_price": _num(output2.get("pchs_avg_pric")) or None,
    }


def resolve_bucket(orders: list[dict], summary: dict | None) -> dict:
    """한 버킷(주문일·종목·매매구분)의 합계를 개별 주문 상태로 환원한다.

    orders : [{"id": .., "qty": .., "open": bool}] — 그 버킷의 시스템 기록 전부
             (이미 filled 처리된 것도 합계에 포함되므로 반드시 함께 넘긴다)
    summary: parse_daily_ccld_summary 결과

    반환: {"resolved": bool, "reason": str,
           "fills": {order_id: {"filled_qty": int, "filled_price": float|None,
                                "remain_qty": int}}}

    ★ 애매하면 절대 추측하지 않는다. resolved=False + reason 을 돌려주고
      호출자가 사람에게 보이게 한다. (조용한 실패 금지)
    """
    def unresolved(reason):
        return {"resolved": False, "reason": reason, "fills": {}}

    if summary is None:
        return unresolved("브로커 체결 합계(output2) 없음")
    if not orders:
        return unresolved("대조할 시스템 주문 기록 없음")

    ours = sum(o["qty"] for o in orders)
    if summary["ord_qty"] != ours:
        return unresolved(
            f"주문수량 불일치 — 브로커 {summary['ord_qty']}주 vs 시스템 기록 "
            f"{ours}주 (시스템 밖 수동주문 또는 기록 누락 의심)")

    ccld, price = summary["ccld_qty"], summary["avg_price"]

    # ── 전량 체결 / 전량 미체결은 주문이 여러 건이어도 명확하게 나뉜다 ──
    if ccld == summary["ord_qty"]:
        return {"resolved": True, "reason": "전량 체결",
                "fills": {o["id"]: {"filled_qty": o["qty"], "filled_price": price,
                                    "remain_qty": 0} for o in orders}}
    if ccld == 0:
        return {"resolved": True, "reason": "전량 미체결",
                "fills": {o["id"]: {"filled_qty": 0, "filled_price": None,
                                    "remain_qty": o["qty"]} for o in orders}}

    # ── 부분체결: 주문이 1건일 때만 귀속이 유일하게 결정된다 ──
    if len(orders) == 1:
        o = orders[0]
        return {"resolved": True, "reason": "부분 체결",
                "fills": {o["id"]: {"filled_qty": ccld, "filled_price": price,
                                    "remain_qty": o["qty"] - ccld}}}

    return unresolved(
        f"부분체결({ccld}/{summary['ord_qty']}주)을 같은 날·같은 종목의 "
        f"주문 {len(orders)}건에 나눠 귀속할 수 없음 — 사람 확인 필요")


def should_escalate(created_at: datetime, now: datetime | None = None) -> bool:
    """주문일이 지났는데도 체결 상태를 확정하지 못했으면 사람에게 올린다.

    '접수'인 채로 조용히 남아 있는 것이 무인 운영에서 가장 위험하다.
    """
    now = now or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.astimezone()
    return order_date_kst(created_at) < order_date_kst(now)
