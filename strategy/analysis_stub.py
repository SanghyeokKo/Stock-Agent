"""Stage C(LLM 정성 분석)의 자리. Stage A 검증(Gate 2) 전까지는 중립 스텁.

교체 시점: dry_run 복기 2회 통과 후. Pydantic 스키마(6문 검증 필드 포함)는
CONVERSATIONAL_STRATEGY_LEARNING.md 2.1절 참조.
"""


def analyze(collected: dict) -> dict:
    """중립 반환 — Policy에 영향 없음. LLM 도입 시 이 함수만 교체."""
    return {"model": "stub", "stocks": [], "market_summary": "stage-a: llm disabled"}
