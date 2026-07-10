from strategy.dsl import StrategyRule
from strategy.policy import OrderCandidate, build_orders
from strategy.risk import RiskLimits, validate_order
from strategy.signals import compute_signals

HOLDINGS = [{"symbol": "005930", "name": "삼성전자", "quantity": 2,
             "avg_price": 80000, "current_price": 72000}]   # -10% 손실 중
QUOTES = {"005930": {"price": 72000, "change_rate": -1.0},
          "000660": {"price": 200000, "change_rate": 2.0}}
TARGETS = {"005930": 15.0, "000660": 20.0}
PARAMS = {"drift_threshold_pct": 5.0, "slippage_pct": 0.5}

STOP_LOSS = StrategyRule(name="손절 -7%", rule_type="exit_trigger", status="active",
                         conditions=[{"metric": "drawdown_from_avg",
                                      "operator": "<=", "value": -7}],
                         action_params={"sell_scope": "full"})
NO_CHASE = StrategyRule(name="급등 추격 금지", rule_type="entry_filter", status="active",
                        conditions=[{"metric": "daily_change_pct",
                                     "operator": ">", "value": 5}])
VETO = StrategyRule(name="시장 급락 정지", rule_type="veto", status="active",
                    conditions=[{"metric": "market_daily_change_pct",
                                 "operator": "<=", "value": -3}])


def _signals(market_chg=0.0, cash=856_000):
    return compute_signals(HOLDINGS, QUOTES, TARGETS, cash=cash,
                           market_daily_change_pct=market_chg)


def test_stop_loss_creates_sell_and_rebalance_buys():
    res = build_orders(_signals(), [STOP_LOSS, NO_CHASE], PARAMS)
    sides = {(c.symbol, c.side) for c in res.candidates}
    assert ("005930", "SELL") in sides       # 손절 발동 (-10% <= -7%)
    assert ("000660", "BUY") in sides        # 미보유 20% 목표 → 매수
    assert res.vetoed_by is None


def test_veto_blocks_everything():
    res = build_orders(_signals(market_chg=-4.0), [STOP_LOSS, VETO], PARAMS)
    assert res.vetoed_by == "시장 급락 정지"
    assert res.candidates == []


def test_entry_filter_blocks_surging_stock():
    quotes = dict(QUOTES, **{"000660": {"price": 200000, "change_rate": 7.5}})  # 급등
    sig = compute_signals(HOLDINGS, quotes, TARGETS, cash=856_000)
    res = build_orders(sig, [NO_CHASE], PARAMS)
    assert not any(c.symbol == "000660" and c.side == "BUY" for c in res.candidates)


def test_risk_rejects_over_limit_order():
    sig = _signals()
    limits = RiskLimits(max_order_amount=100_000)
    big = OrderCandidate("000660", "BUY", 5, 201_000, "test")   # 1,005,000원
    r = validate_order(big, sig, limits, todays_order_count=0)
    assert r.passed is False and r.checks["order_amount_cap"] is False


def test_risk_rejects_oversell():
    sig = _signals()
    c = OrderCandidate("005930", "SELL", 999, 71_600, "test")
    r = validate_order(c, sig, RiskLimits(), 0)
    assert r.passed is False and r.checks["holding_sufficient"] is False


def test_risk_min_cash_guard():
    sig = _signals(cash=120_000)   # 총자산 264,000 / 현금 45%
    c = OrderCandidate("000660", "BUY", 1, 100_000, "test")     # 매수 후 현금 7.5%
    r = validate_order(c, sig, RiskLimits(min_cash_pct=10.0, max_weight_per_stock=60), 0)
    assert r.checks["min_cash_kept"] is False
