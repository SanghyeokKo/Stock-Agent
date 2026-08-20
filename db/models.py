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
    qty: Mapped[int] = mapped_column(Integer)          # Policy가 제안한 수량 (사람이 줄여도 보존)
    # 사람이 승인 단계에서 조정한 실제 주문 수량. None이면 제안 전량 그대로 승인.
    # qty를 덮어쓰지 않는 이유: '시스템이 얼마를 제안했나'가 4주 검증의 원자료다.
    approved_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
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
    # status: submitted | filled | partial | canceled | expired_canceled
    #       | error       — 브로커가 명시적으로 거부 (체결 없음이 확정)
    #       | unconfirmed — 접수/체결 여부 확정 불가. 사람이 계좌를 봐야 한다.
    #                       ★ error와 절대 합치지 말 것 (실제 체결이 숨는다)
    #       | simulated   — mock 브로커
    status: Mapped[str] = mapped_column(String(24), default="submitted")
    filled_qty: Mapped[int] = mapped_column(Integer, default=0)         # 체결 수량 (부분체결 추적)
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)                        # 마지막 체결확인 시각
    raw_response: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssetSnapshot(Base):
    __tablename__ = "asset_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    total_asset: Mapped[int] = mapped_column(BigInteger)
    cash: Mapped[int] = mapped_column(BigInteger)
    holdings: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StockMaster(Base):
    """종목 마스터 — 검색·화이트리스트·유니버스의 단일 진실 공급원(SSOT).

    LLM이 지어낸 종목코드를 차단하는 화이트리스트 역할도 겸한다.
    """
    __tablename__ = "stock_master"
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), index=True)
    market: Mapped[str] = mapped_column(String(20), default="KOSPI")   # KOSPI|KOSDAQ
    sector: Mapped[str] = mapped_column(String(50), default="")
    is_tradable: Mapped[bool] = mapped_column(Boolean, default=True)   # 관리종목/거래정지 제외
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StrategyProposal(Base):
    """전략 변경 제안 — 종목 발굴(Stage D)과 대화형 학습이 함께 쓰는 승인 큐.

    kind:
      - target_change : 목표 비중 변경 (종목 발굴 결과)
      - rule_add      : 규칙 추가 (대화형 학습 결과)
      - rule_retire   : 규칙 은퇴
    payload: kind별 구조화된 변경 내용 (승인 시 이것만 적용됨)
    """
    __tablename__ = "strategy_proposals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    payload: Mapped[dict] = mapped_column(JSONB)          # 실행되는 것은 이것뿐
    rationale: Mapped[str] = mapped_column(Text, default="")       # 근거
    counter_evidence: Mapped[str] = mapped_column(Text, default="")  # 반대 근거(필수)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)    # 스크리닝 수치/뉴스 URL
    rag_verification: Mapped[dict] = mapped_column(JSONB, default=dict)  # 학습 내용 교차검증
    impact_preview: Mapped[dict] = mapped_column(JSONB, default=dict)    # 승인 시 영향 시뮬
    conflicts: Mapped[list] = mapped_column(JSONB, default=list)   # 기존 전략과 상충
    source: Mapped[str] = mapped_column(String(20), default="discovery")  # discovery|chat
    source_conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_statement: Mapped[str] = mapped_column(Text, default="")  # 대화 원문(참고용)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
