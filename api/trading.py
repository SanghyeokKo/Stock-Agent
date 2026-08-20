"""자동매매 제어 API — 전략/규칙/데몬/판단로그."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.database import SessionLocal
from db.models import (DecisionLog, MetricRegistry, OrderProposal, RuleChangeLog,
                       Strategy, StrategyRuleRow, TradeLog)
from strategy.dsl import StrategyRule, validate_rule
from strategy.rule_engine import find_conflicts
from trading import daemon
from trading.cycle import run_cycle

router = APIRouter(prefix="/api/v1/trading", tags=["trading"])


# ── 전략 ──────────────────────────────────────────
class StrategyUpdate(BaseModel):
    targets: dict[str, float] | None = None
    params: dict | None = None
    risk_limits: dict | None = None
    mode: str | None = None            # dry_run만 허용 (승격은 조건표 통과 후 별도)


@router.get("/strategy")
def get_strategy():
    with SessionLocal() as s:
        st = s.query(Strategy).filter_by(is_active=True).first()
        if not st:
            raise HTTPException(404, "활성 전략 없음 — python -m db.seed 실행 필요")
        return {"version": st.version, "mode": st.mode, "targets": st.targets,
                "params": st.params, "risk_limits": st.risk_limits,
                "rebalance_cron": st.rebalance_cron}


@router.put("/strategy")
def update_strategy(body: StrategyUpdate):
    if body.mode:
        raise HTTPException(403, "모드 변경은 POST /trading/mode 로만 가능")
    with SessionLocal() as s:
        st = s.query(Strategy).filter_by(is_active=True).first()
        if not st:
            raise HTTPException(404, "활성 전략 없음")
        for f in ("targets", "params", "risk_limits", "mode"):
            v = getattr(body, f)
            if v is not None:
                setattr(st, f, v)
        st.version += 1
        s.commit()
        return {"ok": True, "version": st.version}


# ── 규칙 (DSL) ────────────────────────────────────
@router.get("/rules")
def list_rules(status: str | None = None):
    with SessionLocal() as s:
        q = s.query(StrategyRuleRow)
        if status:
            q = q.filter_by(status=status)
        return [{"rule_id": str(r.rule_id), "name": r.name, "rule_type": r.rule_type,
                 "conditions": r.conditions, "action_params": r.action_params,
                 "status": r.status, "source": r.source} for r in q.all()]


class RuleProposal(BaseModel):
    name: str
    rule_type: str
    conditions: list[dict]
    action_params: dict = {}
    user_statement: str = ""
    source_conversation_id: str | None = None


@router.post("/rules/propose")
def propose_rule(body: RuleProposal):
    """규칙 제안 — 검증 통과 시 'proposed'로 저장 (active 아님!). 승인은 별도 API."""
    rule = StrategyRule(name=body.name, rule_type=body.rule_type,
                        conditions=body.conditions, action_params=body.action_params,
                        source="user_learning", user_statement=body.user_statement,
                        source_conversation_id=body.source_conversation_id)
    with SessionLocal() as s:
        available = {m.metric for m in s.query(MetricRegistry).filter_by(is_available=True)}
        errors = validate_rule(rule, available)
        if errors:
            raise HTTPException(422, {"errors": errors})

        existing = [StrategyRule(rule_id=str(r.rule_id), name=r.name,
                                 rule_type=r.rule_type, conditions=r.conditions,
                                 status="active")
                    for r in s.query(StrategyRuleRow).filter_by(status="active")]
        conflicts = find_conflicts(rule, existing)

        s.add(StrategyRuleRow(name=rule.name, rule_type=rule.rule_type,
                              conditions=[c.model_dump() for c in rule.conditions],
                              action_params=rule.action_params, source="user_learning",
                              user_statement=body.user_statement,
                              source_conversation_id=body.source_conversation_id,
                              status="proposed"))
        s.commit()
        return {"status": "proposed", "conflicts": conflicts,
                "note": "승인 전에는 매매에 반영되지 않습니다"}


@router.post("/rules/{rule_id}/approve")
def approve_rule(rule_id: str):
    with SessionLocal() as s:
        r = s.query(StrategyRuleRow).filter_by(rule_id=rule_id).first()
        if not r or r.status != "proposed":
            raise HTTPException(404, "proposed 상태의 규칙이 아님")
        active_cnt = s.query(StrategyRuleRow).filter_by(status="active").count()
        if active_cnt >= 10:
            raise HTTPException(409, "활성 규칙 상한(10개) 도달 — 하나를 은퇴시키세요")
        st = s.query(Strategy).filter_by(is_active=True).first()
        r.status, r.activated_at = "active", datetime.now(timezone.utc)
        st.version += 1
        s.add(RuleChangeLog(rule_id=r.rule_id, change="approved",
                            strategy_version_after=st.version))
        s.commit()
        return {"ok": True, "strategy_version": st.version}


@router.post("/rules/{rule_id}/retire")
def retire_rule(rule_id: str, note: str = ""):
    with SessionLocal() as s:
        r = s.query(StrategyRuleRow).filter_by(rule_id=rule_id, status="active").first()
        if not r:
            raise HTTPException(404, "active 규칙 아님")
        st = s.query(Strategy).filter_by(is_active=True).first()
        r.status, r.retired_at = "retired", datetime.now(timezone.utc)
        st.version += 1
        s.add(RuleChangeLog(rule_id=r.rule_id, change="retired",
                            strategy_version_after=st.version, note=note))
        s.commit()
        return {"ok": True}


# ── HITL 승인 큐 (Step 5) ─────────────────────────
def _expire_stale(s):
    """만료 시각이 지난 pending 제안을 expired로 정리 (기본값: 실행 안 함)."""
    now = datetime.now(timezone.utc)
    for p in s.query(OrderProposal).filter_by(status="pending"):
        if p.expires_at and now > p.expires_at:
            p.status = "expired"
    s.commit()


@router.get("/approvals")
def list_approvals():
    with SessionLocal() as s:
        _expire_stale(s)
        rows = (s.query(OrderProposal).filter_by(status="pending")
                 .order_by(OrderProposal.id).all())
        return [{"id": p.id, "cycle_id": str(p.cycle_id), "symbol": p.symbol,
                 "side": p.side, "qty": p.qty, "limit_price": p.limit_price,
                 "reasoning": p.reasoning, "risk_check_result": p.risk_check_result,
                 "created_at": str(p.created_at), "expires_at": str(p.expires_at)}
                for p in rows]


class ApproveBody(BaseModel):
    qty: int | None = None      # 사람이 조정한 승인 수량 (None = 제안 전량)


@router.post("/approvals/{proposal_id}/approve")
def approve_proposal(proposal_id: int, body: ApproveBody | None = None):
    """사람 승인 → 유일한 실행 경로(executor)로 주문. 실패 사유는 그대로 반환.

    body.qty로 수량을 줄여 일부만 승인할 수 있다(증량은 executor가 거부).
    줄인 나머지는 다음 사이클이 실제 보유량 기준으로 편차를 다시 계산하므로,
    편차가 임계값 이상 남아 있으면 후보로 재생성된다.
    """
    from execution.order_executor import (ExecutionError, QtyOverrideError,
                                          execute_proposal)
    try:
        return execute_proposal(proposal_id, decided_by="user",
                                qty_override=(body.qty if body else None))
    except QtyOverrideError as e:      # 입력 오류 — 제안은 pending 그대로 남는다
        raise HTTPException(400, str(e))
    except ExecutionError as e:
        raise HTTPException(409, str(e))


class RejectBody(BaseModel):
    note: str = ""


@router.post("/approvals/{proposal_id}/reject")
def reject_proposal(proposal_id: int, body: RejectBody):
    with SessionLocal() as s:
        p = s.get(OrderProposal, proposal_id)
        if not p or p.status != "pending":
            raise HTTPException(404, "pending 제안 아님")
        p.status, p.decided_at = "rejected", datetime.now(timezone.utc)
        p.reasoning = (p.reasoning or "") + f"\n[거부 사유] {body.note}"
        s.commit()
        return {"ok": True, "id": proposal_id}


# ── 모드 전환 게이트 (Step 5) ─────────────────────
class ModeBody(BaseModel):
    mode: str                       # dry_run | approval | auto
    confirm: str = ""               # auto 전환 시 "PROMOTE" 필수


@router.post("/mode")
def set_mode(body: ModeBody):
    if body.mode not in ("dry_run", "approval", "auto"):
        raise HTTPException(400, "mode는 dry_run|approval|auto")
    if body.mode == "auto" and body.confirm != "PROMOTE":
        raise HTTPException(403,
            "auto 승격은 승격 조건표(거부율<30%, 4주 운영 등) 확인 후 "
            'confirm="PROMOTE" 와 함께 요청하세요')
    with SessionLocal() as s:
        st = s.query(Strategy).filter_by(is_active=True).first()
        if not st:
            raise HTTPException(404, "활성 전략 없음")
        st.mode = body.mode
        st.version += 1
        s.commit()
        return {"ok": True, "mode": st.mode, "version": st.version}


# ── 체결 관리 (Step C) ───────────────────────────
@router.get("/trades")
def list_trades(limit: int = 20):
    """최근 주문/체결 내역."""
    with SessionLocal() as s:
        rows = (s.query(TradeLog).order_by(TradeLog.id.desc()).limit(limit).all())
        # 주문가(limit_price)는 제안(proposal)에서 가져와 미체결 시에도 표시
        prop_prices, prop_qtys = {}, {}
        pids = [t.proposal_id for t in rows if t.proposal_id]
        if pids:
            for p in s.query(OrderProposal).filter(OrderProposal.id.in_(pids)).all():
                prop_prices[p.id] = float(p.limit_price)
                prop_qtys[p.id] = p.qty          # 사람이 줄였는지 화면에서 보이게
        return [{"id": t.id, "proposal_id": t.proposal_id,
                 "broker_order_id": t.broker_order_id, "symbol": t.symbol,
                 "side": t.side, "qty": t.qty, "filled_qty": t.filled_qty,
                 "filled_price": float(t.filled_price) if t.filled_price else None,
                 "limit_price": prop_prices.get(t.proposal_id),
                 "proposed_qty": prop_qtys.get(t.proposal_id),
                 "status": t.status,
                 "last_checked_at": str(t.last_checked_at) if t.last_checked_at else None,
                 "created_at": str(t.created_at)} for t in rows]


@router.post("/trades/reconcile")
def reconcile(cancel_stale: bool = True):
    """체결 상태 갱신 + 오래된 미체결 취소 (수동 트리거 — 데몬도 주기 실행)."""
    from execution.fill_manager import reconcile_fills
    return reconcile_fills(cancel_stale=cancel_stale)


# ── 데몬 / 사이클 / 판단로그 ──────────────────────
@router.post("/daemon/start")
def daemon_start():
    return {"status": daemon.start_daemon()}


@router.post("/daemon/pause")
def daemon_pause():
    return {"status": daemon.pause_daemon()}


@router.post("/daemon/kill")
def daemon_kill():
    """킬스위치 — 데몬 정지 + pending 제안 만료 + 미체결 주문 즉시 취소."""
    with SessionLocal() as s:
        n = (s.query(OrderProposal).filter_by(status="pending")
              .update({"status": "expired"}))
        s.commit()
    # 브로커에 걸린 미체결 지정가도 즉시 취소 (stale 여부 무시하고 전부)
    canceled = {"canceled": 0, "errors": ["reconcile 미실행"]}
    try:
        from execution.fill_manager import reconcile_fills
        canceled = reconcile_fills(cancel_stale=True)
    except Exception as e:
        canceled = {"canceled": 0, "errors": [str(e)]}
    return {"status": daemon.kill_daemon(), "expired_pendings": n,
            "order_cancel": canceled}


@router.get("/daemon/status")
def daemon_st():
    return daemon.daemon_status()


@router.post("/cycle/run")
def cycle_run():
    """개발용 수동 트리거 — 장시간 기다리지 않고 사이클 검증."""
    return run_cycle(trigger="manual")


@router.get("/rule-health")
def rule_health():
    """활성 규칙의 지표 가용성 — '조용히 안 도는 규칙'을 UI에 경고하기 위함."""
    with SessionLocal() as s:
        last = (s.query(DecisionLog).order_by(DecisionLog.id.desc()).first())
        if not last:
            return {"available": True, "dormant": [], "note": "판단 기록 없음"}
        llm = last.llm_analysis or {}
        return {"dormant": llm.get("dormant_rules", []),
                "detail": llm.get("rule_health", {}),
                "checked_at": str(last.created_at)}


@router.get("/decisions")
def decisions(limit: int = 10):
    """판단 로그 — 복기에 필요한 근거를 함께 내려준다.

    UI에서 복기 메모를 쓰려면 '왜 이 판단이 나왔는지'가 같은 화면에 있어야 한다.
    (게이트 탈락 항목, LLM이 본 뉴스, 종목별 지표)
    """
    with SessionLocal() as s:
        rows = (s.query(DecisionLog).order_by(DecisionLog.id.desc()).limit(limit).all())
        out = []
        for d in rows:
            llm = d.llm_analysis or {}
            collected = d.collected_data or {}
            out.append({
                "id": d.id, "cycle_id": str(d.cycle_id),
                "strategy_version": d.strategy_version, "final_action": d.final_action,
                "virtual_fills": d.virtual_fills, "risk_checks": d.risk_checks,
                "outcomes": getattr(d, "outcomes", None) or [],
                "policy_audit": d.policy_audit or [],
                "quote_errors": {
                    sym: q.get("error")
                    for sym, q in (collected.get("quotes") or {}).items()
                    if q.get("error")
                },
                "quote_health": collected.get("quote_health"),
                "dormant_rules": llm.get("dormant_rules", []),
                # 복기에 필요한 지표만 추린 요약 (전체 signals는 너무 무겁다)
                "signals_summary": {
                    sym: {k: m.get(k) for k in (
                        "current_price", "weight_pct", "target_weight_pct",
                        "drift_pct", "daily_change_pct", "per", "pbr",
                        "news_sentiment", "drawdown_from_avg")}
                    for sym, m in ((d.signals or {}).get("symbols") or {}).items()
                },
                "review_note": d.review_note or "",
                "llm": {"model": llm.get("model"),
                        "summary": llm.get("market_summary", "")[:300],
                        # LLM이 실제로 본 기사 — 판단 근거의 원본
                        "news_used": llm.get("news_used", {}),
                        # 뉴스 0건이 '기사 없음'인지 '수집 실패'인지 구분
                        "news_errors": llm.get("news_errors", {}),
                        # 같은 기사를 근거로 종목마다 반대 감성을 매긴 경우
                        "shared_evidence_conflicts": llm.get("shared_evidence_conflicts", []),
                        "stocks": [{"symbol": st.get("symbol"),
                                    "sentiment": st.get("sentiment"),
                                    "confidence": st.get("effective_confidence"),
                                    "raw_confidence": st.get("confidence"),
                                    "gate_passed": st.get("gate_passed"),
                                    # 어떤 검증 항목에서 떨어졌는가
                                    "gate_failed": [k for k, v in
                                                    (st.get("gate_checks") or {}).items()
                                                    if not v],
                                    "evidence_ids": st.get("evidence_ids", []),
                                    # LLM 출력 원문 전체 — 게이트 오탐을 화면에서
                                    # 바로 확인하려면 요약이 아니라 원문이 필요하다
                                    "reasoning": st.get("reasoning", ""),
                                    "counter_evidence": st.get("counter_evidence", ""),
                                    "invalidation_condition": st.get("invalidation_condition", ""),
                                    "max_loss_scenario": st.get("max_loss_scenario", ""),
                                    # 위험문구_없음 탈락 시 실제로 걸린 문구와 문맥
                                    "forbidden_hits": st.get("forbidden_hits", [])}
                                   for st in llm.get("stocks", [])]},
                "created_at": str(d.created_at),
            })
        return out

class ReviewNote(BaseModel):
    note: str


@router.patch("/decisions/{decision_id}/review")
def save_review(decision_id: int, body: ReviewNote):
    """복기 메모 저장 — Gate 2 승격 조건(체결 건 전수 복기)의 입력 창구."""
    with SessionLocal() as s:
        d = s.get(DecisionLog, decision_id)
        if not d:
            raise HTTPException(404, "decision 없음")
        d.review_note = body.note
        s.commit()
        return {"ok": True, "id": decision_id}
