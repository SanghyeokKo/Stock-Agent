"""충돌 검사 — 오탐(false positive) 제거 검증."""
from strategy.dsl import StrategyRule
from strategy.rule_engine import find_conflicts

STOP_LOSS = StrategyRule(
    name="손절선 -7%", rule_type="exit_trigger", status="active",
    conditions=[{"metric": "drawdown_from_avg", "operator": "<=", "value": -7}])

TAKE_PROFIT = StrategyRule(
    name="익절 +15%", rule_type="exit_trigger", status="active",
    conditions=[{"metric": "drawdown_from_avg", "operator": ">=", "value": 15}])


def test_stop_loss_and_take_profit_do_not_conflict():
    """손실 구간(<=-7)과 수익 구간(>=15)은 절대 안 겹친다 — 오탐이면 안 된다."""
    assert find_conflicts(TAKE_PROFIT, [STOP_LOSS]) == []
    assert find_conflicts(STOP_LOSS, [TAKE_PROFIT]) == []


def test_genuinely_overlapping_rules_still_flagged():
    """진짜 겹치는 규칙(둘 다 -10% 이하에서 발동)은 여전히 잡아야 한다."""
    a = StrategyRule(name="손절 A", rule_type="exit_trigger", status="active",
                     conditions=[{"metric": "drawdown_from_avg", "operator": "<=", "value": -10}])
    b = StrategyRule(name="손절 B", rule_type="exit_trigger", status="active",
                     conditions=[{"metric": "drawdown_from_avg", "operator": "<=", "value": -5}])
    # a(<=-10)는 b(<=-5) 구간에 완전히 포함 → 겹침
    assert len(find_conflicts(a, [b])) == 1


def test_boundary_touching_is_conflict():
    """경계값이 정확히 맞닿으면(둘 다 포함) 겹침으로 본다."""
    a = StrategyRule(name="A", rule_type="entry_filter", status="active",
                     conditions=[{"metric": "per", "operator": ">=", "value": 30}])
    b = StrategyRule(name="B", rule_type="entry_filter", status="active",
                     conditions=[{"metric": "per", "operator": "<=", "value": 30}])
    assert len(find_conflicts(a, [b])) == 1   # per==30에서 둘 다 발동 가능


def test_different_rule_type_no_conflict():
    """지표가 같아도 rule_type이 다르면(진입 필터 vs 매도 트리거) 비교 대상 아님."""
    entry = StrategyRule(name="고PER 매수 제외", rule_type="entry_filter", status="active",
                         conditions=[{"metric": "per", "operator": ">", "value": 30}])
    exitr = StrategyRule(name="저PER 매도", rule_type="exit_trigger", status="active",
                         conditions=[{"metric": "per", "operator": "<", "value": 30}])
    assert find_conflicts(entry, [exitr]) == []
