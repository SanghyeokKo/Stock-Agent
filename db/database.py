"""DB 연결 — DATABASE_URL 환경변수 (기본: 로컬 Docker PostgreSQL)."""
import os
from dotenv import load_dotenv
load_dotenv()
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql+psycopg2://postgres:dev@localhost:5432/postgres"
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def init_db():
    """개발 단계용 스키마 생성. 운영 전환 시 Alembic 마이그레이션으로 대체."""
    from db import models  # noqa: F401
    Base.metadata.create_all(engine)
