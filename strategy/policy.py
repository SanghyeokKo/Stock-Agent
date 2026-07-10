"""Policy 계층 — 시그널 + 활성 규칙을 결합해 주문 후보를 확정한다.

수량·가격 결정은 100% 이 코드의 몫이다. LLM은 개입하지 않는다.
Stage A: 목표비중 리밸런싱 + DSL 규칙 적용.
"""
import math
from dataclasses import dataclass, field

from strategy.dsl import StrategyRule
from strategy.rule_engine import active_by_type, check_veto, rule_fires
from strategy.signals import round_to_tick


@dataclass
class OrderCandidate:
    symbol: str
    side: str                      # BUY | SELL
    qty: int
    limit_price: int
    reason: str
    rule_refs: list[str] = field(default_factory=list)


@dataclass
class PolicyResult:
    candidates: list[OrderCandidate]
    vetoed_by: str | None          # 발동된 veto 규칙명
    audit: list[dict]              # 판단 과정 전체 (decision_logs용)


def build_orders(
    signals: dict,                 # compute_signals() 출력
    rules: list[StrategyRule],
    params: dict,                  # {drift_threshold_pct, slippage_pct, ...} ← 전략 명세서/DB
) -> PolicyResult:
    audit: list[dict] = []
    sym_sig = signals["symbols"]
    pf = signals["portfolio"]

    # ── 0) veto: 발동 시 전체 중단 ──
    veto = check_veto(rules, pf)
    if veto:
        audit.append({"step": "veto", "rule": veto.name, "fired": True})
        return PolicyResult([], veto.name, audit)

    threshold = params.get("drift_threshold_pct", 5.0)
    slip = params.get("slippage_pct", 0.5) / 100
    total_asset = pf["total_asset"]
    candidates: list[OrderCandidate] = []

    # ── 1) exit_trigger 규칙 → 매도 후보 (손절 등) ──
    for rule in active_by_type(rules, "exit_trigger"):
        for sym, m in sym_sig.items():
            if m["quantity"] > 0 and rule_fires(rule, m):
                scope = rule.action_params.get("sell_scope", "full")
                qty = m["quantity"] if scope == "full" else max(1, m["quantity"] // 2)
                price = round_to_tick(m["current_price"] * (1 - slip), "SELL")
                candidates.append(OrderCandidate(sym, "SELL", qty, price,
                                                 f"exit_trigger: {rule.name}", [rule.rule_id]))
                audit.append({"step": "exit_trigger", "rule": rule.name, "symbol": sym})

    exit_syms = {c.symbol for c in candidates}

    # ── 2) 리밸런싱: 괴리 해소 (exit 대상 제외) ──
    for sym, m in sym_sig.items():
        if sym in exit_syms or m["current_price"] is None:
            continue
        drift = m["drift_pct"]
        if drift <= -threshold:      # 부족 → 매수
            amount = (-drift / 100) * total_asset
            price = round_to_tick(m["current_price"] * (1 + slip), "BUY")
            qty = math.floor(amount / price)
            if qty == 0:
                # 최소 거래 단위 처리: 목표 금액 < 1주 가격일 때,
                # 1주 매수가 목표+threshold를 초과하지 않으면 1주 허용
                post = m["weight_pct"] + price / total_asset * 100
                if post <= m["target_weight_pct"] + threshold:
                    qty = 1
                    audit.append({"step": "min_lot_buy", "symbol": sym})
            if qty >= 1:
                candidates.append(OrderCandidate(sym, "BUY", qty, price,
                                                 f"rebalance: 비중 {drift:+.1f}%p", []))
                audit.append({"step": "rebalance_buy", "symbol": sym, "drift": drift})
        elif drift >= threshold and m["quantity"] > 0:   # 초과 → 매도
            amount = (drift / 100) * total_asset
            price = round_to_tick(m["current_price"] * (1 - slip), "SELL")
            qty = min(m["quantity"], math.floor(amount / price))
            if qty >= 1:
                candidates.append(OrderCandidate(sym, "SELL", qty, price,
                                                 f"rebalance: 비중 {drift:+.1f}%p", []))
                audit.append({"step": "rebalance_sell", "symbol": sym, "drift": drift})

    # ── 3) entry_filter: 매수 후보 제거 ──
    for rule in active_by_type(rules, "entry_filter"):
        kept = []
        for c in candidates:
            if c.side == "BUY" and rule_fires(rule, sym_sig.get(c.symbol, {})):
                audit.append({"step": "entry_filter", "rule": rule.name,
                              "symbol": c.symbol, "removed": True})
            else:
                kept.append(c)
        candidates = kept

    # ── 4) position_limit: 매수 수량 상한 보정 ──
    for rule in active_by_type(rules, "position_limit"):
        cap = rule.action_params.get("max_weight_pct")
        if cap is None:
            continue
        for c in candidates:
            if c.side != "BUY":
                continue
            m = sym_sig.get(c.symbol, {})
            post_weight = m["weight_pct"] + (c.qty * c.limit_price / total_asset * 100)
            if post_weight > cap:
                allowed_amt = max(0.0, (cap - m["weight_pct"]) / 100 * total_asset)
                new_qty = math.floor(allowed_amt / c.limit_price)
                audit.append({"step": "position_limit", "rule": rule.name,
                              "symbol": c.symbol, "qty": f"{c.qty}->{new_qty}"})
                c.qty = new_qty
                c.rule_refs.append(rule.rule_id)
        candidates = [c for c in candidates if c.qty >= 1]

    return PolicyResult(candidates, None, audit)
