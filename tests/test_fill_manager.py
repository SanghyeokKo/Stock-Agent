"""Step C — 체결 정산 순수 로직 검증 (DB/네트워크 불필요)."""
from datetime import datetime, timedelta, timezone

from execution.fill_utils import classify_fill, is_stale

KST = timezone(timedelta(hours=9))


def test_is_stale_true_when_old():
    old = datetime.now(timezone.utc) - timedelta(minutes=15)
    assert is_stale(old, stale_minutes=10) is True


def test_is_stale_false_when_fresh():
    fresh = datetime.now(timezone.utc) - timedelta(minutes=3)
    assert is_stale(fresh, stale_minutes=10) is False


def test_is_stale_naive_interpreted_as_local():
    """naive datetime은 로컬 시간대로 해석되어야 한다 (UTC 오인 금지).

    now를 명시적으로 넘겨, 로컬에서 30분 전 시각이 stale로 잡히는지 확인.
    """
    # 로컬 tz 기준 '지금'과 '30분 전 naive'
    local_now = datetime.now().astimezone()
    naive_30min_ago = (local_now - timedelta(minutes=30)).replace(tzinfo=None)
    assert is_stale(naive_30min_ago, now=local_now, stale_minutes=10) is True


def test_is_stale_naive_fresh_not_stale():
    local_now = datetime.now().astimezone()
    naive_3min_ago = (local_now - timedelta(minutes=3)).replace(tzinfo=None)
    assert is_stale(naive_3min_ago, now=local_now, stale_minutes=10) is False


def test_classify_full_fill():
    assert classify_fill(filled_qty=10, remain_qty=0) == "filled"


def test_classify_partial():
    assert classify_fill(filled_qty=4, remain_qty=6) == "partial"


def test_classify_open():
    assert classify_fill(filled_qty=0, remain_qty=10) == "open"
