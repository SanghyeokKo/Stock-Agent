"""Rule Engine — 활성(active) 규칙을 시그널에 대해 결정적으로 평가한다."""
from strategy.dsl import RuleCondition, StrategyRule


def condition_met(cond: RuleCondition, metrics: dict) -> bool | None:
    """단일 조건 평가. 지표 값이 없으면 None(판단 불가 → 규칙 미발동, 보수적)."""
    v = metrics.get(cond.metric)
    if v is None:
        return None
    ops = {
        ">": v > cond.value, ">=": v >= cond.value,
        "<": v < cond.value, "<=": v <= cond.value,
        "==": v == cond.value,
        "between": cond.value <= v <= (cond.value2 if cond.value2 is not None else cond.value),
    }
    return ops[cond.operator]


def rule_fires(rule: StrategyRule, metrics: dict) -> bool:
    """모든 조건(AND)이 True일 때만 발동. None이 하나라도 있으면 미발동."""
    results = [condition_met(c, metrics) for c in rule.conditions]
    return all(r is True for r in results)


def active_by_type(rules: list[StrategyRule], rtype: str) -> list[StrategyRule]:
    return sorted(
        [r for r in rules if r.status == "active" and r.rule_type == rtype],
        key=lambda r: r.priority,
    )


def check_veto(rules: list[StrategyRule], portfolio_metrics: dict) -> StrategyRule | None:
    """veto 규칙은 포트폴리오 레벨 지표로 평가. 발동 시 이번 사이클 전체 중단."""
    for r in active_by_type(rules, "veto"):
        if rule_fires(r, portfolio_metrics):
            return r
    return None


def find_conflicts(new_rule: StrategyRule, existing: list[StrategyRule]) -> list[str]:
    """신규 규칙과 기존 활성 규칙의 명백한 모순 감지 (동일 지표·반대 방향 중첩)."""
    conflicts = []
    opposite = {">": ("<", "<="), ">=": ("<", "<="), "<": (">", ">="), "<=": (">", ">=")}
    for nc in new_rule.conditions:
        for r in existing:
            if r.status != "active":
                continue
            for ec in r.conditions:
                if ec.metric == nc.metric and ec.operator in opposite.get(nc.operator, ()):
                    # 같은 지표를 반대 방향으로 거는 동종 규칙 → 상충 후보
                    if r.rule_type == new_rule.rule_type:
                        conflicts.append(
                            f"기존 규칙 '{r.name}'과 지표 '{nc.metric}'에서 방향 상충 가능"
                        )
    return conflicts
