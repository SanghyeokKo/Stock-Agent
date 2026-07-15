"""지표 가용성 진단 — '규칙이 있는데 조용히 안 도는' 상태를 드러낸다.

활성 규칙이 참조하는 지표가 실제 시그널에 값으로 존재하는지 검사하여,
값이 없으면 dormant(휴면) 규칙으로 표시한다. UI가 이를 경고로 노출한다.
"""
from strategy.dsl import StrategyRule


def diagnose(rules: list[StrategyRule], signals: dict) -> dict:
    """반환: {rule_id: {name, metrics, available, dormant_reason}}"""
    sym_metrics = signals.get("symbols", {})
    pf_metrics = signals.get("portfolio", {})
    report = {}

    for r in rules:
        if r.status != "active":
            continue
        needed = [c.metric for c in r.conditions]
        pool = pf_metrics if r.rule_type == "veto" else None

        missing = []
        for m in needed:
            if pool is not None:                    # veto: 포트폴리오 지표
                if pool.get(m) is None:
                    missing.append(m)
            else:                                   # 종목 지표: 하나라도 값이 있으면 가용
                has_any = any(v.get(m) is not None for v in sym_metrics.values())
                if not has_any:
                    missing.append(m)

        report[r.rule_id] = {
            "name": r.name,
            "metrics": needed,
            "available": not missing,
            "dormant_reason": (f"지표 값 없음: {', '.join(missing)}" if missing else None),
        }
    return report


def dormant_rules(report: dict) -> list[str]:
    return [v["name"] for v in report.values() if not v["available"]]
