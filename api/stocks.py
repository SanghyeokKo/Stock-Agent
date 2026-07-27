"""종목 시세 API — 현재가/일괄시세/캔들/지수/랭킹.

시세 브로커(get_quote_broker)를 통해 조회. QUOTE_BROKER_PROVIDER=toss면 토스.
프론트 경로에 맞춰 엔드포인트를 제공한다.
"""
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/stocks", tags=["stocks"])
# 지수는 프론트가 /api/v1/market/indices 로 부르므로 별도 라우터
market_router = APIRouter(prefix="/api/v1/market", tags=["market"])


def _qb():
    from brokers.factory import get_quote_broker
    return get_quote_broker()


@router.get("/{symbol}/quote")
def quote(symbol: str, market: str = "KR", exchange: str = "NAS"):
    try:
        b = _qb()
        q = (b.get_domestic_quote(symbol) if market.upper() == "KR"
             else b.get_overseas_quote(symbol, exchange))
        return q.to_dict()
    except Exception as e:
        raise HTTPException(502, f"시세 조회 실패: {e}")


@router.get("/quotes")
def quotes(symbols: str):
    """일괄 시세 — symbols=콤마구분. {symbol: {price, change_rate, name}}."""
    syms = [s.strip() for s in symbols.split(",") if s.strip()]
    if not syms:
        return {}
    try:
        b = _qb()
        # 토스는 get_quotes_batch 지원 (효율적). 없으면 단건 반복(KIS).
        if hasattr(b, "get_quotes_batch"):
            return b.get_quotes_batch(syms)
        out = {}
        for sym in syms:
            try:
                q = b.get_domestic_quote(sym)
                out[sym] = {"price": q.price, "change_rate": q.change_rate,
                            "name": getattr(q, "name", sym)}
            except Exception as e:
                out[sym] = {"price": None, "change_rate": None, "error": str(e)}
        return out
    except Exception as e:
        raise HTTPException(502, f"일괄 시세 실패: {e}")


@router.get("/{symbol}/candles")
def candles(symbol: str, count: int = 120):
    """일봉 캔들 — 차트용. [{time, open, high, low, close, volume}] (과거→최신)."""
    try:
        b = _qb()
        if hasattr(b, "get_candles"):
            return b.get_candles(symbol, count=count)
        # 토스가 아닌 브로커 폴백: KIS 캔들 모듈
        from brokers.candles import get_daily_candles
        return get_daily_candles(symbol, count=count)
    except Exception as e:
        raise HTTPException(502, f"캔들 조회 실패: {e}")


@router.get("/ranking")
def ranking(type: str = "MARKET_TRADING_AMOUNT", count: int = 20):
    """거래대금/등락률 랭킹 (종목명 포함)."""
    try:
        b = _qb()
        if not hasattr(b, "get_ranking"):
            return []
        rows = b.get_ranking(ranking_type=type, count=count)
        # 종목명 보강 (하이브리드: DB 우선 + 토스)
        if hasattr(b, "_resolve_names"):
            names = b._resolve_names([r["symbol"] for r in rows])
            for r in rows:
                r["name"] = names.get(r["symbol"], r["symbol"])
        return rows
    except Exception as e:
        raise HTTPException(502, f"랭킹 조회 실패: {e}")


@market_router.get("/indices")
def market_indices():
    """코스피/코스닥 지수 현재가 + 등락률."""
    try:
        b = _qb()
        if hasattr(b, "get_market_indices"):
            return b.get_market_indices(["KOSPI", "KOSDAQ"])
        return {}
    except Exception as e:
        raise HTTPException(502, f"지수 조회 실패: {e}")
