"""Step C 마이그레이션 — trade_logs에 체결 추적 컬럼 추가.

실행: python -m scripts.migrate_step_c
"""
from sqlalchemy import text

from db.database import engine


def migrate():
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE trade_logs "
            "ADD COLUMN IF NOT EXISTS filled_qty INTEGER DEFAULT 0"))
        conn.execute(text(
            "ALTER TABLE trade_logs "
            "ADD COLUMN IF NOT EXISTS last_checked_at TIMESTAMPTZ"))
        # status 길이 확장 (expired_canceled 등 긴 값 대응)
        conn.execute(text(
            "ALTER TABLE trade_logs ALTER COLUMN status TYPE VARCHAR(24)"))
    print("✅ trade_logs 체결추적 컬럼(filled_qty, last_checked_at) 준비 완료")


if __name__ == "__main__":
    migrate()
