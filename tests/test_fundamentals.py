"""재무지표 규칙이 '진짜로' 작동하는지 검증 — Step A의 핵심 회귀 테스트."""
from strategy.dsl import StrategyRule
from strategy.metric_health import diagnose, dormant_rules
from strategy.policy import build_orders
from strategy.rule_engine import rule_fires
from strategy.signals import compute_signals

HOLDINGS = []
QUOTES = {"005930": {"price": 70000, "change_rate": 0.5},
          "000660": {"price": 200000, "change_rate": 1.0}}
TARGETS = {"005930": 30.0, "000660": 20.0}
FUNDAMENTALS = {
    "005930": {"per": 12.0, "pbr": 1.2, "roe": 10.0, "sector_code": "전기전자"},
    "000660": {"per": 45.0, "pbr": 3.0, "roe": 6.7, "sector_code": "전기전자"},  # 고PER
}
SECTOR_PERS = {"005930": 20.0, "000660": 20.0}   # 업종 평균 PER 20

HIGH_PER_FILTER = StrategyRule(
    name="고PER 매수 제외", rule_type="entry_filter", status="active",
    conditions=[{"metric": "per", "operator": ">", "value": 30}])

SECTOR_PER_FILTER = StrategyRule(
    name="업종대비 고PER 제외", rule_type="entry_filter", status="active",
    conditions=[{"metric": "per_vs_sector", "operator": ">", "value": 1.5}])


def _signals(fundamentals=FUNDAMENTALS, sector_pers=SECTOR_PERS):
    return compute_signals(HOLDINGS, QUOTES, TARGETS, cash=10_000_000,
                           fundamentals=fundamentals, sector_pers=sector_pers)


def test_per_is_actually_populated():
    """Step A 이전엔 per가 None이라 규칙이 조용히 죽었다 — 이제 값이 있어야 한다."""
    s = _signals()
    assert s["symbols"]["005930"]["per"] == 12.0
    assert s["symbols"]["000660"]["per"] == 45.0
    assert s["symbols"]["000660"]["per_vs_sector"] == 2.25   # 45 / 20


def test_high_per_rule_actually_fires():
    s = _signals()
    assert rule_fires(HIGH_PER_FILTER, s["symbols"]["000660"]) is True    # 45 > 30
    assert rule_fires(HIGH_PER_FILTER, s["symbols"]["005930"]) is False   # 12 < 30


def test_per_filter_removes_buy_candidate():
    """실제 주문 후보에서 고PER 종목이 제거되는가 (end-to-end)."""
    s = _signals()
    params = {"drift_threshold_pct": 5.0, "slippage_pct": 0.5}
    res = build_orders(s, [HIGH_PER_FILTER], params)
    buys = {c.symbol for c in res.candidates if c.side == "BUY"}
    assert "005930" in buys        # PER 12 → 통과
    assert "000660" not in buys    # PER 45 → 필터에 걸려 제거


def test_sector_relative_rule():
    s = _signals()
    res = build_orders(s, [SECTOR_PER_FILTER],
                       {"drift_threshold_pct": 5.0, "slippage_pct": 0.5})
    buys = {c.symbol for c in res.candidates if c.side == "BUY"}
    assert "000660" not in buys    # 업종 대비 2.25배 > 1.5


def test_missing_fundamentals_makes_rule_dormant():
    """지표를 못 구하면 규칙이 발동하지 않고, 그 사실이 진단에 드러나야 한다."""
    s = _signals(fundamentals={}, sector_pers={})
    assert s["symbols"]["005930"]["per"] is None
    # 규칙은 미발동 (보수적)
    assert rule_fires(HIGH_PER_FILTER, s["symbols"]["005930"]) is False
    # 그리고 그 사실이 진단으로 노출된다 (조용한 실패 방지)
    report = diagnose([HIGH_PER_FILTER], s)
    assert dormant_rules(report) == ["고PER 매수 제외"]


def test_available_metrics_not_dormant():
    report = diagnose([HIGH_PER_FILTER, SECTOR_PER_FILTER], _signals())
    assert dormant_rules(report) == []
