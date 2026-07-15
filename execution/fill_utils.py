"""체결 관리의 순수 유틸 (DB/네트워크 의존 없음) — 단위 테스트 가능."""
from datetime import datetime, timedelta, timezone

STALE_MINUTES = 10


def is_stale(created_at: datetime, now: datetime | None = None,
             stale_minutes: int = STALE_MINUTES) -> bool:
    """주문이 취소 대상이 될 만큼 오래됐는가. naive datetime은 UTC로 간주."""
    now = now or datetime.now(timezone.utc)
    ca = created_at if created_at.tzinfo else created_at.replace(tzinfo=timezone.utc)
    return (now - ca) > timedelta(minutes=stale_minutes)


def classify_fill(filled_qty: int, remain_qty: int) -> str:
    """체결 수량으로 상태 분류."""
    if remain_qty == 0 and filled_qty > 0:
        return "filled"
    if filled_qty > 0:
        return "partial"
    return "open"
