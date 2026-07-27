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


def _ranges_overlap(op1: str, val1: float, op2: str, val2: float) -> bool:
    """두 단일 조건(operator, value)이 실제로 겹치는 수치 구간을 갖는지 판정.

    예: (>=, -7)과 (<=, -7) → -7 지점에서 겹침 → True
        (<=, -7)과 (>=, 15)  → 손실 구간 vs 수익 구간 → 안 겹침 → False
    '==' 은 등호 비교라 특수 처리.
    """
    def as_range(op, v):
        # (하한, 하한포함, 상한, 상한포함) 형태로 정규화. None은 무한대.
        if op == ">":
            return (v, False, None, None)
        if op == ">=":
            return (v, True, None, None)
        if op == "<":
            return (None, None, v, False)
        if op == "<=":
            return (None, None, v, True)
        return (v, True, v, True)          # ==

    lo1, lo1_inc, hi1, hi1_inc = as_range(op1, val1)
    lo2, lo2_inc, hi2, hi2_inc = as_range(op2, val2)

    lo = max(v for v in (lo1, lo2) if v is not None) if (lo1 is not None or lo2 is not None) else None
    hi = min(v for v in (hi1, hi2) if v is not None) if (hi1 is not None or hi2 is not None) else None
    if lo is None or hi is None:
        return True                        # 한쪽이 무제한이면 항상 겹침
    if lo < hi:
        return True
    if lo > hi:
        return False
    # lo == hi: 경계 포함 여부까지 봐야 진짜 겹침
    lo_inc = lo1_inc if lo == lo1 else lo2_inc
    hi_inc = hi1_inc if hi == hi1 else hi2_inc
    return bool(lo_inc and hi_inc)


def find_conflicts(new_rule: StrategyRule, existing: list[StrategyRule]) -> list[str]:
    """신규 규칙과 기존 활성 규칙의 명백한 모순 감지.

    같은 지표·같은 rule_type이어도 조건 구간이 실제로 겹치지 않으면
    (예: 손절 -7% 이하 vs 익절 +15% 이상) 상충으로 보지 않는다.
    """
    conflicts = []
    for nc in new_rule.conditions:
        if not isinstance(nc.value, (int, float)):
            continue                       # 문자열 등가비교는 겹침 판정 생략
        for r in existing:
            if r.status != "active" or r.rule_type != new_rule.rule_type:
                continue
            for ec in r.conditions:
                if ec.metric != nc.metric:
                    continue
                if not isinstance(ec.value, (int, float)):
                    continue
                if _ranges_overlap(nc.operator, nc.value, ec.operator, ec.value):
                    conflicts.append(
                        f"기존 규칙 '{r.name}'과 지표 '{nc.metric}'에서 조건 구간이 겹칩니다"
                    )
    return conflicts
