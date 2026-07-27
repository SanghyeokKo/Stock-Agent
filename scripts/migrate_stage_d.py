"""Stage D 마이그레이션 — stock_master, strategy_proposals 테이블 생성.

실행: python -m scripts.migrate_stage_d
"""
from db.database import init_db


def migrate():
    init_db()          # create_all: 신규 테이블만 생성 (기존 테이블은 건드리지 않음)
    print("✅ stock_master / strategy_proposals 테이블 준비 완료")


if __name__ == "__main__":
    migrate()
