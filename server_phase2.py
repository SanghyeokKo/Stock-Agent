"""Phase 2 백엔드 서버 — Phase 1 챗봇 API와 공존 가능 (다른 포트 또는 라우터 통합).

실행: python server_phase2.py  →  http://127.0.0.1:8001/docs
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from api import portfolio, stocks, trading
from db.database import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()               # 개발용 create_all (운영 전환 시 Alembic)
    yield
    from trading.daemon import kill_daemon
    kill_daemon()           # 서버 종료 시 스케줄러 정리


app = FastAPI(title="Stock Agent Phase 2 API", lifespan=lifespan)
app.include_router(portfolio.router)
app.include_router(stocks.router)
app.include_router(trading.router)


@app.get("/api/v1/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server_phase2:app", host="127.0.0.1", port=8001)