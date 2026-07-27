"""통합 서버 — Phase 1 챗봇 + Phase 2 자동매매 API."""
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from graph.builder import build_graph
# ── Phase 2 라우터 & DB ──
from api import portfolio, stocks, trading, strategy_lab, diagnose_news
from db.database import init_db


# ── lifespan: 시작 시 DB 초기화, 종료 시 데몬 정리 ──
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield
    from trading.daemon import kill_daemon
    kill_daemon()


app = FastAPI(title="Stock Agent (Phase 1 + 2)", lifespan=lifespan)

# ── Phase 2 API 라우터 등록 ──
app.include_router(diagnose_news.router)
app.include_router(portfolio.router)
app.include_router(stocks.router)
app.include_router(trading.router)
app.include_router(strategy_lab.router)
app.include_router(stocks.market_router)

# ── Phase 1 챗봇 (기존 내용 그대로) ──
_graph = build_graph()


class ChatRequest(BaseModel):
    message: str
    thread_id: Optional[str] = None


class ChatResponse(BaseModel):
    thread_id: str
    intent: Optional[str]
    reply: str
    structured_output: Optional[dict] = None


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="빈 메시지는 보낼 수 없습니다.")
    thread_id = req.thread_id or f"web-{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": thread_id}}
    try:
        result = _graph.invoke({"messages": [("user", req.message)]}, config)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"에이전트 실행 실패: {e}")
    return ChatResponse(
        thread_id=thread_id,
        intent=result.get("intent"),
        reply=result["messages"][-1].content,
        structured_output=(
            result.get("structured_output")
            if result.get("intent") == "portfolio" else None
        ),
    )


@app.get("/api/health")
def health():
    return {"status": "ok"}


# ── 정적 프론트 서빙 ──
_WEB_DIR = Path(__file__).parent / "web"
app.mount("/web", StaticFiles(directory=str(_WEB_DIR)), name="web")


@app.get("/")
def index():
    return FileResponse(_WEB_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=False)