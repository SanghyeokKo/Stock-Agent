"""전략 제안 적용기 — 승인된 StrategyProposal을 실제 전략에 반영하는 유일한 경로.

주문 실행이 execution/order_executor.py 한 곳뿐이듯,
전략 변경도 이 함수 한 곳에서만 일어난다 (감사 추적 보장).
"""
from datetime import datetime, timezone

from db.database import SessionLocal
from db.models import (RuleChangeLog, Strategy, StrategyProposal, StrategyRuleRow)

MAX_ACTIVE_RULES = 10


class ApplyError(Exception):
    pass


def apply_proposal(proposal_id: int, note: str = "",
                   overrides: dict | None = None) -> dict:
    """승인된 제안을 전략에 반영.

    overrides: {symbol: weight_pct} — 종목 편입 제안 승인 시 사람이 비중을 직접 조정.
    """
    overrides = overrides or {}
    with SessionLocal() as s:
        p = s.get(StrategyProposal, proposal_id)
        if not p:
            raise ApplyError("제안 없음")
        if p.status != "pending":
            raise ApplyError(f"이미 처리된 제안 (status={p.status})")

        strat = s.query(Strategy).filter_by(is_active=True).first()
        if not strat:
            raise ApplyError("활성 전략 없음")

        if p.kind == "target_change":
            # payload의 targets_after는 '제안 생성 시점'의 스냅샷이라 낡을 수 있다.
            # 같은 발굴에서 나온 제안을 여러 개 승인하면 뒤엣것이 앞엣것을 지운다.
            # → 통째로 교체하지 말고, 현재 목표비중에 이 제안의 변경분만 얹는다.
            after = dict(strat.targets or {})
            picks = p.payload.get("picks") or []
            if picks:
                for pick in picks:
                    sym = pick.get("symbol")
                    if not sym:
                        continue
                    w = overrides.get(sym, pick.get("proposed_weight_pct", 0))
                    if w and float(w) > 0:
                        after[sym] = round(float(w), 1)
                    else:
                        after.pop(sym, None)      # 0%면 편입 취소/종목 제외
            else:
                # picks가 없는 옛 형식 제안은 기존 방식으로 처리
                after = dict(p.payload.get("targets_after") or {})
                for sym, w in overrides.items():
                    if w <= 0:
                        after.pop(sym, None)
                    else:
                        after[sym] = round(float(w), 1)
            if sum(after.values()) > 95:
                raise ApplyError("주식 목표비중 합계가 95%를 초과 — 현금 여력 부족")
            strat.targets = after
            detail = {"targets": after}

        elif p.kind == "rule_add":
            active = s.query(StrategyRuleRow).filter_by(status="active").count()
            if active >= MAX_ACTIVE_RULES:
                raise ApplyError(
                    f"활성 규칙 상한({MAX_ACTIVE_RULES}) 도달 — 기존 규칙을 먼저 은퇴시키세요")
            r = p.payload["rule"]
            row = StrategyRuleRow(
                name=r["name"], rule_type=r["rule_type"],
                conditions=r["conditions"], action_params=r.get("action_params", {}),
                source="user_learning" if p.source == "chat" else "discovery",
                user_statement=p.user_statement,
                source_conversation_id=p.source_conversation_id,
                rag_verification=p.rag_verification,
                status="active", activated_at=datetime.now(timezone.utc),
            )
            s.add(row)
            s.flush()
            s.add(RuleChangeLog(rule_id=row.rule_id, change="approved",
                                strategy_version_after=strat.version + 1,
                                note=f"제안 #{p.id} 승인: {note}"))
            detail = {"rule_id": str(row.rule_id), "name": row.name}

        elif p.kind == "rule_retire":
            rid = p.payload["rule_id"]
            row = s.query(StrategyRuleRow).filter_by(rule_id=rid, status="active").first()
            if not row:
                raise ApplyError("은퇴 대상 활성 규칙을 찾지 못함")
            row.status, row.retired_at = "retired", datetime.now(timezone.utc)
            s.add(RuleChangeLog(rule_id=row.rule_id, change="retired",
                                strategy_version_after=strat.version + 1, note=note))
            detail = {"retired": row.name}
        else:
            raise ApplyError(f"알 수 없는 제안 종류: {p.kind}")

        strat.version += 1
        p.status = "approved"
        p.decided_at = datetime.now(timezone.utc)
        p.decision_note = note
        s.commit()
        return {"ok": True, "proposal_id": p.id, "kind": p.kind,
                "strategy_version": strat.version, "detail": detail}


def reject_proposal(proposal_id: int, note: str = "") -> dict:
    """거부 — 사유는 학습 데이터로 보존 (왜 사람과 AI의 판단이 달랐는가)."""
    with SessionLocal() as s:
        p = s.get(StrategyProposal, proposal_id)
        if not p or p.status != "pending":
            raise ApplyError("pending 제안 아님")
        p.status = "rejected"
        p.decided_at = datetime.now(timezone.utc)
        p.decision_note = note
        s.commit()
        return {"ok": True, "proposal_id": p.id}
