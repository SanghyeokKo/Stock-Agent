"""규칙 DSL — 자연어 학습 내용이 변환되어 저장되는 실행 가능한 규칙 스키마.

대원칙: 실행되는 것은 이 DSL뿐이다. 자연어(user_statement)는 참고 기록용.
"""
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

RuleType = Literal["entry_filter", "exit_trigger", "position_limit", "veto"]
RuleStatus = Literal["proposed", "active", "rejected", "retired"]
Operator = Literal[">", ">=", "<", "<=", "==", "between"]


class RuleCondition(BaseModel):
    metric: str                     # metric_registry 화이트리스트 검증 대상
    operator: Operator
    value: float
    value2: Optional[float] = None  # between 전용

    @model_validator(mode="after")
    def _between_needs_value2(self):
        if self.operator == "between" and self.value2 is None:
            raise ValueError("between 연산자는 value2가 필요합니다")
        return self


class StrategyRule(BaseModel):
    rule_id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    rule_type: RuleType
    conditions: list[RuleCondition] = Field(min_length=1)  # AND 결합
    action_params: dict = Field(default_factory=dict)
    priority: int = 100             # 낮을수록 먼저, veto는 항상 최우선
    # ── 출처·이력 ──
    source: Literal["base_strategy", "user_learning"] = "base_strategy"
    source_conversation_id: Optional[str] = None
    user_statement: str = ""
    rag_verification: dict = Field(default_factory=dict)
    status: RuleStatus = "proposed"
    version: int = 1
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# 지표별 허용 수치 범위 — LLM 파싱 사고(-100% 손절 등) 차단용
METRIC_BOUNDS: dict[str, tuple[float, float]] = {
    "per": (0, 200),
    "per_vs_sector": (0, 10),
    "pbr": (0, 30),
    "daily_change_pct": (-30, 30),
    "drawdown_from_avg": (-30, 30),   # 익절(+)도 표현 가능하도록 상한 확장
    "drawdown_from_peak": (-30, 0),   # 트레일링 스톱: 고점 대비 하락률
    "weight_pct": (0, 100),
    "days_since_last_trade": (0, 60),
    "ma20_deviation_pct": (-50, 50),
    "news_sentiment": (-1, 1),
    "market_daily_change_pct": (-15, 15),
}


def validate_rule(rule: StrategyRule, available_metrics: set[str]) -> list[str]:
    """규칙 생성/승인 전 필수 검증. 반환: 오류 메시지 목록 (빈 리스트 = 통과)."""
    errors: list[str] = []
    for c in rule.conditions:
        if c.metric not in available_metrics:
            errors.append(f"미지원 지표: '{c.metric}' (metric_registry에 없음)")
            continue
        lo, hi = METRIC_BOUNDS.get(c.metric, (float("-inf"), float("inf")))
        for v in [c.value] + ([c.value2] if c.value2 is not None else []):
            if not (lo <= v <= hi):
                errors.append(f"'{c.metric}' 값 {v}가 허용 범위 [{lo}, {hi}]를 벗어남")
    if rule.rule_type == "position_limit" and "max_weight_pct" not in rule.action_params:
        errors.append("position_limit 규칙은 action_params.max_weight_pct 필요")
    return errors
