"""Risk Rule Engine — 어떤 상위 계층(LLM·Policy 버그 포함)도 뚫을 수 없는 최종 게이트.

pytest 없이 배포 금지 계층. 순수 함수로만 구성해 테스트 용이성 확보.
"""
from dataclasses import dataclass

from strategy.policy import OrderCandidate
from strategy.signals import krx_tick_size


@dataclass
class RiskLimits:
    max_weight_per_stock: float = 30.0     # 단일 종목 상한 %
    max_order_amount: int = 1_000_000      # 1회 주문 상한 (원)
    daily_order_limit: int = 5
    min_cash_pct: float = 10.0             # 최소 현금 보유 %


@dataclass
class RiskResult:
    passed: bool
    checks: dict            # 항목별 통과 여부 (decision_logs 기록용)


def validate_order(
    c: OrderCandidate,
    signals: dict,          # compute_signals() 출력
    limits: RiskLimits,
    todays_order_count: int,
) -> RiskResult:
    pf = signals["portfolio"]
    m = signals["symbols"].get(c.symbol, {})
    amount = c.qty * c.limit_price
    total = pf["total_asset"]

    checks = {"qty_positive": c.qty >= 1,
              "known_symbol": c.symbol in signals["symbols"],
              "order_amount_cap": amount <= limits.max_order_amount,
              "daily_order_cap": todays_order_count < limits.daily_order_limit,
              "tick_aligned": c.limit_price % krx_tick_size(c.limit_price) == 0}

    if c.side == "BUY":
        post_weight = m.get("weight_pct", 0) + (amount / total * 100 if total else 100)
        checks["single_stock_cap"] = post_weight <= limits.max_weight_per_stock + 1e-6
        cash_after = pf["cash"] - amount
        checks["min_cash_kept"] = (cash_after / total * 100 if total else 0) >= limits.min_cash_pct
        checks["cash_sufficient"] = cash_after >= 0
    else:  # SELL
        checks["holding_sufficient"] = c.qty <= m.get("quantity", 0)

    return RiskResult(all(checks.values()), checks)
