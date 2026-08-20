"""부분 승인 마이그레이션 — order_proposals에 approved_qty 컬럼 추가.

사람이 승인 단계에서 수량을 줄여 주문한 경우, '제안 수량(qty)'과
'실제 주문 수량(approved_qty)'을 함께 남기기 위한 컬럼이다.
기존 행은 NULL = 조정 없음(제안 전량 승인)으로 해석된다.

실행: python -m scripts.migrate_partial_approve
"""
from sqlalchemy import text

from db.database import engine


def migrate():
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE order_proposals "
            "ADD COLUMN IF NOT EXISTS approved_qty INTEGER"))
    print("✅ order_proposals.approved_qty 준비 완료 "
          "(NULL = 제안 전량 승인, 값 있으면 사람이 조정한 수량)")


if __name__ == "__main__":
    migrate()
