"""Phase 2 DB 모델 — 설계서 v3 + 대화형 전략 학습 스키마."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (BigInteger, Boolean, DateTime, Integer, Numeric,
                        String, Text)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from db.database import Base


def now():
    return datetime.now(timezone.utc)


class Strategy(Base):
    """전략 본문 — 명세서(STRATEGY_SPEC.md)의 수치가 사는 곳. 코드 하드코딩 금지."""
    __tablename__ = "strategies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(20), default="dry_run")  # dry_run|approval|auto
    version: Mapped[int] = mapped_column(Integer, default=1)
    targets: Mapped[dict] = mapped_column(JSONB, default=dict)        # {symbol: 목표비중%}
    params: Mapped[dict] = mapped_column(JSONB, default=dict)         # drift_threshold_pct 등
    risk_limits: Mapped[dict] = mapped_column(JSONB, default=dict)
    rebalance_cron: Mapped[str] = mapped_column(String(50), default="0 10 * * 1-5")
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class StrategyRuleRow(Base):
    __tablename__ = "strategy_rules"
    rule_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True,
                                               default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    rule_type: Mapped[str] = mapped_column(String(20))
    conditions: Mapped[list] = mapped_column(JSONB)
    action_params: Mapped[dict] = mapped_column(JSONB, default=dict)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    source: Mapped[str] = mapped_column(String(20), default="base_strategy")
    source_conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_statement: Mapped[str] = mapped_column(Text, default="")
    rag_verification: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="proposed")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MetricRegistry(Base):
    __tablename__ = "metric_registry"
    metric: Mapped[str] = mapped_column(String(50), primary_key=True)
    description: Mapped[str] = mapped_column(Text, default="")
    data_source: Mapped[str] = mapped_column(String(50), default="")
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)


class RuleChangeLog(Base):
    __tablename__ = "rule_change_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rule_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    change: Mapped[str] = mapped_column(String(20))   # proposed|approved|rejected|retired
    strategy_version_after: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DecisionLog(Base):
    """매 사이클의 판단 전체 기록 — 감사 추적 + 복기의 원천."""
    __tablename__ = "decision_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cycle_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), default=uuid.uuid4)
    strategy_version: Mapped[int] = mapped_column(Integer, default=1)
    collected_data: Mapped[dict] = mapped_column(JSONB, default=dict)
    signals: Mapped[dict] = mapped_column(JSONB, default=dict)
    llm_analysis: Mapped[dict] = mapped_column(JSONB, default=dict)
    policy_audit: Mapped[list] = mapped_column(JSONB, default=list)
    risk_checks: Mapped[list] = mapped_column(JSONB, default=list)
    final_action: Mapped[str] = mapped_column(String(30), default="no_action")
    virtual_fills: Mapped[list] = mapped_column(JSONB, default=list)   # dry_run 가상 체결
    outcomes: Mapped[list] = mapped_column(JSONB, default=list)        # N일 후 가상 손익 (backfill)
    review_note: Mapped[str] = mapped_column(Text, default="")         # 사람의 복기 메모
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OrderProposal(Base):
    """HITL 승인 큐 (Step 5에서 사용, 스키마는 지금 확정)."""
    __tablename__ = "order_proposals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cycle_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    symbol: Mapped[str] = mapped_column(String(20))
    side: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    limit_price: Mapped[int] = mapped_column(Integer)
    reasoning: Mapped[str] = mapped_column(Text, default="")
    risk_check_result: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    idempotency_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), unique=True,
                                                       default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TradeLog(Base):
    __tablename__ = "trade_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    proposal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    broker_order_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    symbol: Mapped[str] = mapped_column(String(20))
    side: Mapped[str] = mapped_column(String(4))
    qty: Mapped[int] = mapped_column(Integer)
    filled_price: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="submitted")
    raw_response: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssetSnapshot(Base):
    __tablename__ = "asset_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    total_asset: Mapped[int] = mapped_column(BigInteger)
    cash: Mapped[int] = mapped_column(BigInteger)
    holdings: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
