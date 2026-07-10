from strategy.dsl import StrategyRule, validate_rule
from strategy.rule_engine import check_veto, find_conflicts, rule_fires

STOP_LOSS = StrategyRule(name="손절 -7%", rule_type="exit_trigger", status="active",
                         conditions=[{"metric": "drawdown_from_avg",
                                      "operator": "<=", "value": -7}])
VETO = StrategyRule(name="시장 급락 정지", rule_type="veto", status="active",
                    conditions=[{"metric": "market_daily_change_pct",
                                 "operator": "<=", "value": -3}])


def test_rule_fires():
    assert rule_fires(STOP_LOSS, {"drawdown_from_avg": -8.5}) is True
    assert rule_fires(STOP_LOSS, {"drawdown_from_avg": -2.0}) is False
    # 지표 값 없음(None) → 미발동 (보수적)
    assert rule_fires(STOP_LOSS, {"drawdown_from_avg": None}) is False


def test_veto():
    assert check_veto([VETO], {"market_daily_change_pct": -4.2}) is VETO
    assert check_veto([VETO], {"market_daily_change_pct": -1.0}) is None


def test_validate_rejects_unknown_metric_and_bounds():
    bad = StrategyRule(name="x", rule_type="entry_filter",
                       conditions=[{"metric": "short_interest", "operator": ">", "value": 1}])
    errs = validate_rule(bad, available_metrics={"per", "drawdown_from_avg"})
    assert any("미지원" in e for e in errs)

    extreme = StrategyRule(name="y", rule_type="exit_trigger",
                           conditions=[{"metric": "drawdown_from_avg",
                                        "operator": "<=", "value": -100}])
    errs = validate_rule(extreme, available_metrics={"drawdown_from_avg"})
    assert any("허용 범위" in e for e in errs)   # -100% 손절 파싱사고 차단


def test_conflict_detection():
    new = StrategyRule(name="급등주 추격 매수", rule_type="entry_filter",
                       conditions=[{"metric": "daily_change_pct",
                                    "operator": "<", "value": 5}])
    existing = StrategyRule(name="급등 추격 금지", rule_type="entry_filter", status="active",
                            conditions=[{"metric": "daily_change_pct",
                                         "operator": ">", "value": 5}])
    assert find_conflicts(new, [existing])
