"""매매 사이클 — 수집 → 시그널 → LLM 분석 → Policy → LLM 거부권 → Risk → 기록.

Step 4 변경:
- 예수금: 하드코딩 500만원 → brokers.cash.get_cash_balance() 실제 조회
- LLM: analysis_stub → strategy.analysis (뉴스 감성 + 6문 게이트)
- LLM 거부권: effective_confidence < 0.4 인 종목의 BUY 후보 제거 (설계서 Stage C)
주문 실행 코드는 여전히 이 모듈에 존재하지 않는다 (Step 5의 execution/ 전용).
"""
import uuid
from datetime import datetime, timezone

from db.database import SessionLocal
from db.models import DecisionLog, Strategy, StrategyRuleRow
from strategy import analysis
from strategy.dsl import StrategyRule
from strategy.policy import build_orders
from strategy.risk import RiskLimits, validate_order
from strategy.signals import compute_signals

LLM_VETO_THRESHOLD = 0.4


def _load_active_rules(session) -> list[StrategyRule]:
    rows = session.query(StrategyRuleRow).filter_by(status="active").all()
    return [StrategyRule(
        rule_id=str(r.rule_id), name=r.name, rule_type=r.rule_type,
        conditions=r.conditions, action_params=r.action_params,
        priority=r.priority, source=r.source, status="active",
    ) for r in rows]


def collect_market_state() -> dict:
    """브로커에서 잔고·시세·예수금 수집."""
    try:
        from brokers.factory import get_order_broker, get_quote_broker
    except ImportError:
        from brokers.factory import get_broker as get_order_broker
        get_quote_broker = get_order_broker

    positions = get_order_broker().get_balance()
    holdings = [p.to_dict() for p in positions]

    qb = get_quote_broker()          # 아래 시장지표(코스피 등락률)에서 계속 사용
    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        watch = set((strat.targets or {}).keys()) if strat else set()
    target_symbols = sorted(watch | {h["symbol"] for h in holdings})

    # 시세는 단일 실패점을 두지 않는다: 시세 브로커(토스) 실패 시 주문 브로커(KIS) 폴백
    from brokers.quotes import get_quotes_resilient, summarize_quote_health
    quotes = get_quotes_resilient(target_symbols)
    quote_health = summarize_quote_health(quotes)

    if quote_health["all_failed"]:
        # 데이터 없이 내리는 '아무것도 안 함'은 판단이 아니라 사고다.
        # 여기서 예외를 던지면 run_cycle이 aborted_collect_failed 로 기록한다.
        raise RuntimeError(
            f"전 종목 시세 조회 실패 — 사이클 중단. 사유: {quote_health['first_error']}")
    if quote_health["failed"]:
        print(f"[cycle] ⚠️ 시세 실패 종목: {quote_health['failed']}")
    if quote_health["fallback_used"]:
        print(f"[cycle] ℹ️ KIS 폴백 사용: {quote_health['fallback_used']}")

    # ── Step 4: 예수금 실제 조회 (실패 시 사이클 중단 — 기준점 없는 판단 금지) ──
    from brokers.cash import get_cash_balance
    cash = get_cash_balance()

    # ── 시장 지표: 코스피 당일 등락률 (시장 급락 veto 규칙용) ──
    market_change = 0.0
    try:
        if hasattr(qb, "get_kospi_change_pct"):
            v = qb.get_kospi_change_pct()
            if v is not None:
                market_change = v
    except Exception as e:
        print(f"[cycle] 시장지표 조회 실패(계속): {e}")

    # ── Step A: 재무지표 (PER/PBR/ROE). 실패해도 사이클은 계속 (값 None → 규칙 미발동) ──
    from brokers.fundamentals import get_fundamentals_batch, get_sector_per
    symbols = list(quotes.keys())
    try:
        fundamentals = get_fundamentals_batch(symbols)
    except Exception as e:
        fundamentals = {}
        print(f"[cycle] 재무지표 수집 실패(계속 진행): {e}")

    sector_pers = {}
    for sym, f in fundamentals.items():
        try:
            sp = get_sector_per(f.get("sector_code"))
            if sp:
                sector_pers[sym] = sp
        except Exception:
            pass

    return {"holdings": holdings, "quotes": quotes, "cash": cash,
            "fundamentals": fundamentals, "sector_pers": sector_pers,
            "market_daily_change_pct": market_change,
            "quote_health": quote_health,
            "collected_at": datetime.now(timezone.utc).isoformat()}


def _apply_llm_veto(candidates, llm: dict, audit: list):
    """게이트 통과한 LLM 판단 중 확신도가 낮은 종목의 매수 후보 제거 (거부권만)."""
    conf = {st["symbol"]: st["effective_confidence"] for st in llm.get("stocks", [])}
    kept = []
    for c in candidates:
        if c.side == "BUY" and c.symbol in conf and conf[c.symbol] < LLM_VETO_THRESHOLD:
            audit.append({"step": "llm_veto", "symbol": c.symbol,
                          "confidence": conf[c.symbol],
                          "note": f"LLM 확신도 {conf[c.symbol]:.2f} < {LLM_VETO_THRESHOLD}"})
        else:
            kept.append(c)
    return kept


def run_cycle(trigger: str = "manual") -> dict:
    cycle_id = uuid.uuid4()
    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        if not strat:
            return {"cycle_id": str(cycle_id), "final_action": "no_active_strategy"}

        try:
            collected = collect_market_state()
        except Exception as e:
            s.add(DecisionLog(cycle_id=cycle_id, strategy_version=strat.version,
                              collected_data={"error": str(e), "trigger": trigger},
                              final_action="aborted_collect_failed"))
            s.commit()
            return {"cycle_id": str(cycle_id), "final_action": "aborted_collect_failed",
                    "error": str(e)}

        # ── Step B: 보유 종목 고점 추적 갱신 (트레일링 스톱 기반) ──
        from db.position_tracker import update_peaks
        try:
            peak_drawdowns = update_peaks(collected["holdings"], collected["quotes"])
        except Exception as e:
            peak_drawdowns = {}
            print(f"[cycle] 고점 추적 실패(계속): {e}")

        signals = compute_signals(
            holdings=collected["holdings"], quotes=collected["quotes"],
            targets=strat.targets or {}, cash=collected["cash"],
            fundamentals=collected.get("fundamentals"),
            sector_pers=collected.get("sector_pers"),
            peak_drawdowns=peak_drawdowns,
            market_daily_change_pct=collected.get("market_daily_change_pct", 0.0),
        )

        # ── Step 4: LLM 분석 (실패해도 사이클은 계속 — analysis가 스텁 반환) ──
        names = {sym: q.get("name", sym) for sym, q in collected["quotes"].items()}
        llm = analysis.analyze(collected, signals, symbol_names=names)
        # 감성 점수를 시그널에 병합 → DSL 규칙(news_sentiment 지표)이 사용 가능
        for st in llm.get("stocks", []):
            if st["symbol"] in signals["symbols"] and st.get("gate_passed"):
                signals["symbols"][st["symbol"]]["news_sentiment"] = st["sentiment"]

        rules = _load_active_rules(s)

        # ── Step A: 휴면 규칙 진단 — 지표 값이 없어 '조용히 안 도는' 규칙을 드러낸다 ──
        from strategy.metric_health import diagnose, dormant_rules
        health = diagnose(rules, signals)
        dormant = dormant_rules(health)
        if dormant:
            print(f"[cycle] ⚠️ 휴면 규칙(지표 값 없음): {dormant}")

        policy = build_orders(signals, rules, strat.params or {})

        # ── Step 4: LLM 거부권 (게이트 통과 판단만 반영) ──
        candidates = _apply_llm_veto(policy.candidates, llm, policy.audit)

        limits = RiskLimits(**(strat.risk_limits or {}))
        risk_results, approved = [], []
        for i, c in enumerate(candidates):
            r = validate_order(c, signals, limits, todays_order_count=i)
            risk_results.append({"symbol": c.symbol, "side": c.side, "qty": c.qty,
                                 "limit_price": c.limit_price, "passed": r.passed,
                                 "checks": r.checks, "reason": c.reason})
            if r.passed:
                approved.append(c)

        virtual_fills = [{"symbol": c.symbol, "side": c.side, "qty": c.qty,
                          "virtual_price": c.limit_price} for c in approved]

        # ── Step 5: 모드별 후속 처리 ──
        proposal_ids, exec_results = [], []
        if policy.vetoed_by:
            action = f"vetoed:{policy.vetoed_by}"
        elif not approved:
            action = "no_action" if not candidates else "all_rejected_by_risk"
        elif strat.mode == "dry_run":
            action = "dry_run_recorded"
        else:
            # approval/auto: Risk 통과분을 OrderProposal(pending)로 큐잉
            from datetime import timedelta
            from db.models import OrderProposal
            for c, rc in zip(approved, [r for r in risk_results if r["passed"]]):
                p = OrderProposal(
                    cycle_id=cycle_id, symbol=c.symbol, side=c.side,
                    qty=c.qty, limit_price=c.limit_price,
                    reasoning=c.reason, risk_check_result=rc["checks"],
                    status="pending",
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
                )
                s.add(p)
                s.flush()                      # id 확보
                proposal_ids.append(p.id)
            s.commit()

            if strat.mode == "auto":
                # auto: 동일 실행 경로(executor)를 통해 즉시 실행 — 별도 지름길 없음
                from execution.order_executor import ExecutionError, execute_proposal
                for pid in proposal_ids:
                    try:
                        exec_results.append(execute_proposal(pid, decided_by="auto"))
                    except ExecutionError as e:
                        exec_results.append({"ok": False, "proposal_id": pid,
                                             "error": str(e)})
                action = "auto_executed"
            else:
                action = "proposals_created"   # 사람 승인 대기

        s.add(DecisionLog(
            cycle_id=cycle_id, strategy_version=strat.version,
            collected_data=collected, signals=signals,
            llm_analysis={**llm, "rule_health": health, "dormant_rules": dormant},
            policy_audit=policy.audit, risk_checks=risk_results,
            final_action=action, virtual_fills=virtual_fills,
        ))
        s.commit()

    return {"cycle_id": str(cycle_id), "final_action": action,
            "candidates": len(risk_results), "approved_virtual": len(virtual_fills),
            "proposals": proposal_ids, "executions": exec_results,
            "llm_model": llm.get("model"), "cash": collected["cash"],
            "dormant_rules": dormant}
