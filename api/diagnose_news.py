"""뉴스 수집 진단 — 결과가 0건일 때 '왜' 0건인지까지 보여준다.

조용한 실패를 막는 것이 목적: HTTP 상태, 키 설정 여부, 필터 단계별 개수를 노출한다.
"""
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/diagnose", tags=["diagnose"])


@router.get("/news")
def diagnose_news(name: str = "삼성전자", display: int = 5, days: int = 7):
    """단일 종목 뉴스 검색 — 결과 + 실패 원인(meta) 동시 반환."""
    try:
        from brokers.news import QUERY_SUFFIX, _domain, search_news_with_meta
    except Exception as e:
        raise HTTPException(500, f"brokers/news.py 임포트 실패: {e}")

    items, meta = search_news_with_meta(
        f"{name} {QUERY_SUFFIX}", display=display, days=days)

    hint = None
    if meta.get("error"):
        st = meta.get("http_status")
        if st == 401:
            hint = ("인증 실패 — Client ID/Secret 값 확인. NAVER API HUB > Application > "
                    "[인증 정보]에서 다시 복사하세요 (앞뒤 공백/따옴표 주의).")
        elif st == 403:
            hint = ("권한 없음 — Application에 '뉴스(NAVER_SCH_NEWS)' API가 "
                    "선택되어 있는지 확인하세요.")
        elif st == 429:
            hint = "호출 한도 초과 (검색 API 일 25,000회)."
        elif not meta.get("client_id_set") or not meta.get("client_secret_set"):
            hint = ".env에 키가 없거나 서버가 재시작되지 않음 (load_dotenv는 기동 시 1회)."
        else:
            hint = "네트워크 또는 응답 파싱 오류."
    elif meta.get("total_from_api", 0) > 0 and meta.get("after_recency", 0) == 0:
        hint = (f"API는 {meta['total_from_api']}건을 줬지만 최근 {days}일 필터에서 전부 제외됨. "
                f"가장 최신 기사: {meta.get('newest_pubdate_seen')} / "
                f"서버 시각: {meta.get('server_time_kst')} — 서버 시간이 맞는지 확인.")
    elif meta.get("total_from_api", 0) == 0:
        hint = "API 호출은 성공했으나 검색 결과 자체가 0건. 검색어를 확인하세요."

    return {
        "items": [
            {"title": it["title"], "source": _domain(it["url"]),
             "published_at": it.get("published_at"),
             "content": it["content"][:120], "url": it["url"]}
            for it in items
        ],
        "count": len(items),
        "meta": meta,
        "hint": hint,
    }


@router.get("/news/cycle-preview")
def diagnose_news_cycle():
    """현재 목표 종목 기준으로 사이클이 실제 수집할 뉴스를 미리 본다."""
    try:
        from brokers.news import _domain, search_stock_news_batch
        from db.database import SessionLocal
        from db.models import StockMaster, Strategy
    except Exception as e:
        raise HTTPException(500, f"임포트 실패: {e}")

    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        symbols = list((strat.targets or {}).keys()) if strat else []
        names = {}
        for sym in symbols:
            row = s.get(StockMaster, sym)
            names[sym] = row.name if row and row.name else sym

    if not names:
        return {"note": "활성 전략에 목표 종목이 없습니다.", "symbols": []}

    news = search_stock_news_batch(names, display=3, days=7)
    return {
        "symbols": names,
        "news": {
            sym: [{"title": it["title"], "source": _domain(it["url"]),
                   "published_at": it.get("published_at")} for it in items]
            for sym, items in news.items()
        },
    }
