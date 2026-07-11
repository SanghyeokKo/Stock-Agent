"""자동매매 제어 API — 전략/규칙/데몬/판단로그."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.database import SessionLocal
from db.models import (DecisionLog, MetricRegistry, RuleChangeLog, Strategy,
                       StrategyRuleRow)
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
    if body.mode and body.mode != "dry_run":
        raise HTTPException(403, "모드 승격은 승격 조건표(Gate) 통과 후 별도 절차로만 가능")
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


# ── 데몬 / 사이클 / 판단로그 ──────────────────────
@router.post("/daemon/start")
def daemon_start():
    return {"status": daemon.start_daemon()}


@router.post("/daemon/pause")
def daemon_pause():
    return {"status": daemon.pause_daemon()}


@router.post("/daemon/kill")
def daemon_kill():
    return {"status": daemon.kill_daemon()}


@router.get("/daemon/status")
def daemon_st():
    return daemon.daemon_status()


@router.post("/cycle/run")
def cycle_run():
    """개발용 수동 트리거 — 장시간 기다리지 않고 사이클 검증."""
    return run_cycle(trigger="manual")


@router.get("/decisions")
def decisions(limit: int = 10):
    with SessionLocal() as s:
        rows = (s.query(DecisionLog).order_by(DecisionLog.id.desc()).limit(limit).all())
        out = []
        for d in rows:
            llm = d.llm_analysis or {}
            out.append({
                "id": d.id, "cycle_id": str(d.cycle_id),
                "strategy_version": d.strategy_version, "final_action": d.final_action,
                "virtual_fills": d.virtual_fills, "risk_checks": d.risk_checks,
                "outcomes": getattr(d, "outcomes", None) or [],
                "review_note": d.review_note or "",
                "llm": {"model": llm.get("model"),
                        "summary": llm.get("market_summary", "")[:200],
                        "stocks": [{"symbol": st.get("symbol"),
                                    "sentiment": st.get("sentiment"),
                                    "confidence": st.get("effective_confidence"),
                                    "gate_passed": st.get("gate_passed")}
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
