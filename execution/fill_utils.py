"""체결 관리의 순수 유틸 (DB/네트워크 의존 없음) — 단위 테스트 가능."""
from datetime import datetime, timedelta, timezone

STALE_MINUTES = 10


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
