"""Step B — 익절 / 트레일링 스톱 매도 전략 검증."""
from strategy.dsl import StrategyRule, validate_rule
from strategy.policy import build_orders
from strategy.rule_engine import rule_fires
from strategy.signals import compute_signals

# 삼성전자: 평단 70000, 현재가 84000 (+20% 수익), 고점 90000 대비 -6.7%
HOLDINGS = [{"symbol": "005930", "name": "삼성전자", "quantity": 10,
             "avg_price": 70000, "current_price": 84000}]
QUOTES = {"005930": {"price": 84000, "change_rate": 1.0}}
TARGETS = {"005930": 30.0}
PEAK_DD = {"005930": -6.7}    # 고점 90000 → 현재 84000

TAKE_PROFIT = StrategyRule(
    name="익절 +15%", rule_type="exit_trigger", status="active",
    conditions=[{"metric": "drawdown_from_avg", "operator": ">=", "value": 15}],
    action_params={"sell_scope": "half"})

TRAILING_STOP = StrategyRule(
    name="트레일링 스톱 -5%", rule_type="exit_trigger", status="active",
    conditions=[{"metric": "drawdown_from_peak", "operator": "<=", "value": -5}],
    action_params={"sell_scope": "full"})


def _signals(peak_dd=PEAK_DD):
    return compute_signals(HOLDINGS, QUOTES, TARGETS, cash=2_000_000,
                           peak_drawdowns=peak_dd)


def test_signals_have_profit_and_peak():
    s = _signals()
    m = s["symbols"]["005930"]
    assert m["drawdown_from_avg"] == 20.0        # (84000-70000)/70000
    assert m["drawdown_from_peak"] == -6.7


def test_take_profit_fires_on_gain():
    s = _signals()
    m = s["symbols"]["005930"]
    assert rule_fires(TAKE_PROFIT, m) is True     # +20% >= +15%


def test_take_profit_does_not_fire_on_small_gain():
    small = compute_signals(
        [{"symbol": "005930", "name": "삼성", "quantity": 10,
          "avg_price": 70000, "current_price": 77000}],   # +10%
        QUOTES, TARGETS, cash=2_000_000)
    assert rule_fires(TAKE_PROFIT, small["symbols"]["005930"]) is False  # +10% < +15%


def test_trailing_stop_fires_on_peak_drop():
    s = _signals(peak_dd={"005930": -6.7})
    assert rule_fires(TRAILING_STOP, s["symbols"]["005930"]) is True   # -6.7 <= -5


def test_trailing_stop_holds_near_peak():
    s = _signals(peak_dd={"005930": -2.0})
    assert rule_fires(TRAILING_STOP, s["symbols"]["005930"]) is False  # -2 > -5


def test_take_profit_creates_half_sell_order():
    """익절 발동 시 절반 매도 주문이 생성되는가 (end-to-end)."""
    s = _signals()
    res = build_orders(s, [TAKE_PROFIT], {"drift_threshold_pct": 5, "slippage_pct": 0.5})
    sells = [c for c in res.candidates if c.side == "SELL" and c.symbol == "005930"]
    assert len(sells) == 1
    assert sells[0].qty == 5           # 10주의 절반


def test_trailing_stop_creates_full_sell():
    s = _signals(peak_dd={"005930": -8.0})
    res = build_orders(s, [TRAILING_STOP], {"drift_threshold_pct": 5, "slippage_pct": 0.5})
    sells = [c for c in res.candidates if c.side == "SELL"]
    assert sells and sells[0].qty == 10   # 전량


def test_new_metrics_validate():
    tp = StrategyRule(name="익절", rule_type="exit_trigger",
                      conditions=[{"metric": "drawdown_from_avg", "operator": ">=", "value": 15}])
    ts = StrategyRule(name="트레일링", rule_type="exit_trigger",
                      conditions=[{"metric": "drawdown_from_peak", "operator": "<=", "value": -5}])
    available = {"drawdown_from_avg", "drawdown_from_peak"}
    assert validate_rule(tp, available) == []
    assert validate_rule(ts, available) == []
