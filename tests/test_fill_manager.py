"""Step C — 체결 정산 순수 로직 검증 (DB/네트워크 불필요)."""
from datetime import datetime, timedelta, timezone

from execution.fill_utils import (classify_fill, is_stale, order_date_kst,
                                  parse_daily_ccld_summary, resolve_bucket,
                                  should_escalate)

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


# ── 조회 날짜: '오늘'이 아니라 '주문이 접수된 날' ──────────────
def test_order_date_uses_order_day_not_today():
    """전일 주문을 오늘 날짜로 조회하면 영원히 못 찾는다 (실제 발생 버그)."""
    ordered = datetime(2026, 7, 30, 9, 44, tzinfo=KST)
    assert order_date_kst(ordered) == "20260730"


def test_order_date_converts_utc_to_kst():
    """UTC 23:30 = KST 익일 08:30 — 날짜가 하루 밀리면 조회가 빗나간다."""
    utc_late = datetime(2026, 8, 10, 23, 30, tzinfo=timezone.utc)
    assert order_date_kst(utc_late) == "20260811"


def test_should_escalate_after_order_day_passed():
    ordered = datetime(2026, 8, 10, 11, 12, tzinfo=KST)
    now = datetime(2026, 8, 11, 10, 0, tzinfo=KST)
    assert should_escalate(ordered, now=now) is True


def test_should_not_escalate_same_day():
    ordered = datetime(2026, 8, 11, 9, 5, tzinfo=KST)
    now = datetime(2026, 8, 11, 10, 0, tzinfo=KST)
    assert should_escalate(ordered, now=now) is False


# ── output2(합계) 파싱 ────────────────────────────────────────
def test_parse_summary_normal():
    got = parse_daily_ccld_summary({"tot_ord_qty": "4", "tot_ccld_qty": "4",
                                    "pchs_avg_pric": "167700.0000"})
    assert got == {"ord_qty": 4, "ccld_qty": 4, "avg_price": 167700.0}


def test_parse_summary_handles_nan_price():
    """미체결이면 KIS가 평균가에 '-nan'을 준다 — float()가 터지면 안 된다."""
    got = parse_daily_ccld_summary({"tot_ord_qty": "2", "tot_ccld_qty": "0",
                                    "pchs_avg_pric": "-nan"})
    assert got == {"ord_qty": 2, "ccld_qty": 0, "avg_price": None}


def test_parse_summary_none_when_absent():
    assert parse_daily_ccld_summary(None) is None


# ── 버킷 귀속 ─────────────────────────────────────────────────
def test_resolve_full_fill_single_order():
    r = resolve_bucket([{"id": 7, "qty": 4}],
                       {"ord_qty": 4, "ccld_qty": 4, "avg_price": 167700.0})
    assert r["resolved"] is True
    assert r["fills"][7] == {"filled_qty": 4, "filled_price": 167700.0, "remain_qty": 0}


def test_resolve_full_fill_multiple_orders():
    """전량 체결이면 같은 버킷에 주문이 여러 건이어도 귀속이 명확하다."""
    r = resolve_bucket([{"id": 1, "qty": 2}, {"id": 2, "qty": 3}],
                       {"ord_qty": 5, "ccld_qty": 5, "avg_price": 1000.0})
    assert r["resolved"] is True
    assert r["fills"][1]["filled_qty"] == 2
    assert r["fills"][2]["filled_qty"] == 3


def test_resolve_zero_fill():
    r = resolve_bucket([{"id": 9, "qty": 1}],
                       {"ord_qty": 1, "ccld_qty": 0, "avg_price": None})
    assert r["resolved"] is True
    assert r["fills"][9] == {"filled_qty": 0, "filled_price": None, "remain_qty": 1}


def test_resolve_partial_single_order():
    r = resolve_bucket([{"id": 5, "qty": 10}],
                       {"ord_qty": 10, "ccld_qty": 4, "avg_price": 500.0})
    assert r["resolved"] is True
    assert r["fills"][5] == {"filled_qty": 4, "filled_price": 500.0, "remain_qty": 6}


def test_resolve_partial_multiple_orders_is_unresolved():
    """부분체결을 여러 주문에 나누는 것은 추측이다 — 확정하지 않는다."""
    r = resolve_bucket([{"id": 1, "qty": 5}, {"id": 2, "qty": 5}],
                       {"ord_qty": 10, "ccld_qty": 4, "avg_price": 500.0})
    assert r["resolved"] is False
    assert "나눠 귀속할 수 없음" in r["reason"]


def test_resolve_detects_orders_placed_outside_system():
    """브로커 주문수량이 더 많다 = 시스템이 모르는 주문이 있다 → 확정 금지."""
    r = resolve_bucket([{"id": 1, "qty": 1}],
                       {"ord_qty": 3, "ccld_qty": 3, "avg_price": 1000.0})
    assert r["resolved"] is False
    assert "불일치" in r["reason"]


def test_resolve_unresolved_when_no_summary():
    r = resolve_bucket([{"id": 1, "qty": 1}], None)
    assert r["resolved"] is False
    assert r["fills"] == {}
