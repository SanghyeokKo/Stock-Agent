"""Stage D API — 종목 발굴 · 대화형 규칙 학습 · 전략 제안 승인 · 전 종목 검색."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.database import SessionLocal
from db.models import StockMaster, StrategyProposal
from discovery.discover import run_discovery
from discovery.screener import ScreenCriteria
from learning.applier import ApplyError, apply_proposal, reject_proposal
from learning.rule_learner import learn_from_message, refine_proposal
from learning.weight_adjuster import adjust_weight_from_message

router = APIRouter(prefix="/api/v1/lab", tags=["strategy-lab"])


# ── 전 종목 검색 (종목 마스터 기반) ──
@router.get("/stocks/search")
def search_stocks(q: str, limit: int = 10):
    if len(q.strip()) < 1:
        return []
    kw = q.strip()
    with SessionLocal() as s:
        rows = (s.query(StockMaster)
                 .filter(StockMaster.name.ilike(f"%{kw}%") |
                         StockMaster.symbol.startswith(kw))
                 .filter_by(is_tradable=True)
                 .limit(limit).all())
        return [{"symbol": r.symbol, "name": r.name, "market": r.market} for r in rows]


# ── 종목 발굴 ──
class DiscoverBody(BaseModel):
    market: str = "KOSPI"
    max_candidates: int = 8


@router.post("/discover")
def discover(body: DiscoverBody):
    """스크리닝 → LLM 분석 → 전략 제안(pending) 생성. 주문/전략 변경은 하지 않음."""
    result = run_discovery(ScreenCriteria(market=body.market,
                                          max_candidates=body.max_candidates))
    if "error" in result:
        raise HTTPException(422, result["error"])
    return result


# ── 대화형 규칙 학습 ──
class LearnBody(BaseModel):
    message: str
    conversation_id: str | None = None


@router.post("/learn")
def learn(body: LearnBody):
    """채팅 발화 → 규칙 제안(pending). 승인 전에는 매매에 반영되지 않음."""
    return learn_from_message(body.message, body.conversation_id)


class RefineBody(BaseModel):
    instruction: str
    conversation_id: str | None = None


@router.post("/proposals/{proposal_id}/refine")
def refine(proposal_id: int, body: RefineBody):
    """기존 규칙 제안을 대화로 수정 → 기존 제안 폐기 + 개선된 제안 생성."""
    return refine_proposal(proposal_id, body.instruction, body.conversation_id)


@router.post("/adjust-weight")
def adjust_weight(body: LearnBody):
    """채팅으로 기존 종목의 목표비중 조정 → target_change 제안(pending)."""
    return adjust_weight_from_message(body.message, body.conversation_id)


# ── 전략 제안 승인 큐 ──
@router.get("/proposals")
def list_proposals(status: str = "pending"):
    with SessionLocal() as s:
        rows = (s.query(StrategyProposal).filter_by(status=status)
                 .order_by(StrategyProposal.id.desc()).limit(20).all())
        return [{"id": p.id, "kind": p.kind, "title": p.title, "payload": p.payload,
                 "rationale": p.rationale, "counter_evidence": p.counter_evidence,
                 "rag_verification": p.rag_verification,
                 "impact_preview": p.impact_preview, "conflicts": p.conflicts,
                 "source": p.source, "user_statement": p.user_statement,
                 "evidence": p.evidence, "status": p.status,
                 "created_at": str(p.created_at)} for p in rows]


class DecisionBody(BaseModel):
    note: str = ""
    overrides: dict[str, float] | None = None   # {symbol: 조정된 비중%}


@router.post("/proposals/{proposal_id}/approve")
def approve(proposal_id: int, body: DecisionBody):
    try:
        return apply_proposal(proposal_id, body.note, body.overrides)
    except ApplyError as e:
        raise HTTPException(409, str(e))


@router.post("/proposals/{proposal_id}/reject")
def reject(proposal_id: int, body: DecisionBody):
    try:
        return reject_proposal(proposal_id, body.note)
    except ApplyError as e:
        raise HTTPException(404, str(e))
