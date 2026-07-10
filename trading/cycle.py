"""매매 사이클 — 수집 → 시그널 → (LLM 스텁) → Policy → Risk → 기록.

Stage A: dry_run 전용. 주문 실행 코드는 이 모듈에 존재하지 않는다
(아이디어-주문 물리 분리 원칙 — 실행은 Step 5의 execution/ 모듈에만).
"""
import uuid
from datetime import datetime, timezone

from db.database import SessionLocal
from db.models import DecisionLog, Strategy, StrategyRuleRow
from strategy import analysis_stub
from strategy.dsl import StrategyRule
from strategy.policy import build_orders
from strategy.risk import RiskLimits, validate_order
from strategy.signals import compute_signals


def _load_active_rules(session) -> list[StrategyRule]:
    rows = session.query(StrategyRuleRow).filter_by(status="active").all()
    return [StrategyRule(
        rule_id=str(r.rule_id), name=r.name, rule_type=r.rule_type,
        conditions=r.conditions, action_params=r.action_params,
        priority=r.priority, source=r.source, status="active",
    ) for r in rows]


def collect_market_state() -> dict:
    """브로커에서 잔고·시세 수집. Phase 1 어댑터 재사용 (시세/주문 분리 팩토리)."""
    try:
        from brokers.factory import get_order_broker, get_quote_broker
    except ImportError:                      # 구버전 팩토리 호환
        from brokers.factory import get_broker as get_order_broker
        get_quote_broker = get_order_broker

    positions = get_order_broker().get_balance()          # 잔고는 주문 브로커 기준
    holdings = [p.to_dict() for p in positions]

    qb = get_quote_broker()
    quotes = {}
    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        watch = set((strat.targets or {}).keys()) if strat else set()
    for sym in watch | {h["symbol"] for h in holdings}:
        try:
            q = qb.get_domestic_quote(sym)
            quotes[sym] = {"price": q.price, "change_rate": q.change_rate}
        except Exception as e:               # 부분 실패는 사이클을 죽이지 않는다
            quotes[sym] = {"price": None, "change_rate": None, "error": str(e)}

    # TODO(Step 1): 예수금 조회 TR 연동. 임시로 고정 현금 (dry_run 검증용)
    cash = 5_000_000.0
    return {"holdings": holdings, "quotes": quotes, "cash": cash,
            "collected_at": datetime.now(timezone.utc).isoformat()}


def run_cycle(trigger: str = "manual") -> dict:
    """한 사이클 실행. 반환: 요약 dict (API 응답용). 모든 과정은 decision_logs에 기록."""
    cycle_id = uuid.uuid4()
    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        if not strat:
            return {"cycle_id": str(cycle_id), "final_action": "no_active_strategy"}

        try:
            collected = collect_market_state()
        except Exception as e:
            # 잔고 조회 실패 = 기준점 없음 → 사이클 중단 (설계서 4.3)
            s.add(DecisionLog(cycle_id=cycle_id, strategy_version=strat.version,
                              collected_data={"error": str(e), "trigger": trigger},
                              final_action="aborted_collect_failed"))
            s.commit()
            return {"cycle_id": str(cycle_id), "final_action": "aborted_collect_failed",
                    "error": str(e)}

        signals = compute_signals(
            holdings=collected["holdings"], quotes=collected["quotes"],
            targets=strat.targets or {}, cash=collected["cash"],
        )
        llm = analysis_stub.analyze(collected)            # Stage C 훅 (지금은 중립)
        rules = _load_active_rules(s)
        policy = build_orders(signals, rules, strat.params or {})

        limits = RiskLimits(**(strat.risk_limits or {}))
        risk_results, approved = [], []
        for i, c in enumerate(policy.candidates):
            r = validate_order(c, signals, limits, todays_order_count=i)
            risk_results.append({"symbol": c.symbol, "side": c.side, "qty": c.qty,
                                 "limit_price": c.limit_price, "passed": r.passed,
                                 "checks": r.checks, "reason": c.reason})
            if r.passed:
                approved.append(c)

        if policy.vetoed_by:
            action = f"vetoed:{policy.vetoed_by}"
        elif not approved:
            action = "no_action" if not policy.candidates else "all_rejected_by_risk"
        else:
            action = f"{strat.mode}_recorded"             # dry_run: 기록만

        virtual_fills = [{"symbol": c.symbol, "side": c.side, "qty": c.qty,
                          "virtual_price": c.limit_price} for c in approved]

        s.add(DecisionLog(
            cycle_id=cycle_id, strategy_version=strat.version,
            collected_data=collected, signals=signals, llm_analysis=llm,
            policy_audit=policy.audit, risk_checks=risk_results,
            final_action=action, virtual_fills=virtual_fills,
        ))
        s.commit()

    return {"cycle_id": str(cycle_id), "final_action": action,
            "candidates": len(risk_results), "approved_virtual": len(virtual_fills)}
