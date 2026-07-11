"""Step 4 마이그레이션 — decision_logs에 outcomes 컬럼 추가.

create_all은 기존 테이블에 컬럼을 추가하지 못하므로 ALTER를 직접 실행한다.
실행: python -m scripts.migrate_step4
"""
from sqlalchemy import text

from db.database import engine


def migrate():
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE decision_logs "
            "ADD COLUMN IF NOT EXISTS outcomes JSONB DEFAULT '[]'::jsonb"
        ))
    print("✅ decision_logs.outcomes 컬럼 준비 완료")


if __name__ == "__main__":
    migrate()
