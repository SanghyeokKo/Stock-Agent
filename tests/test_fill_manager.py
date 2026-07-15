"""Step C — 체결 정산 순수 로직 검증 (DB/네트워크 불필요)."""
from datetime import datetime, timedelta, timezone

from execution.fill_utils import classify_fill, is_stale


def test_is_stale_true_when_old():
    old = datetime.now(timezone.utc) - timedelta(minutes=15)
    assert is_stale(old, stale_minutes=10) is True


def test_is_stale_false_when_fresh():
    fresh = datetime.now(timezone.utc) - timedelta(minutes=3)
    assert is_stale(fresh, stale_minutes=10) is False


def test_is_stale_handles_naive_datetime():
    naive = datetime.now() - timedelta(minutes=30)   # tz 없음
    assert is_stale(naive, stale_minutes=10) is True


def test_classify_full_fill():
    assert classify_fill(filled_qty=10, remain_qty=0) == "filled"


def test_classify_partial():
    assert classify_fill(filled_qty=4, remain_qty=6) == "partial"


def test_classify_open():
    assert classify_fill(filled_qty=0, remain_qty=10) == "open"
