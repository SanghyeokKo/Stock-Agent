"""종목 시세 API (검색·캔들·지표는 Step 1 후반 TODO — KIS 일봉 TR: FHKST03010100)."""
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/stocks", tags=["stocks"])


@router.get("/{symbol}/quote")
def quote(symbol: str, market: str = "KR", exchange: str = "NAS"):
    try:
        from brokers.factory import get_quote_broker as gb
    except ImportError:
        from brokers.factory import get_broker as gb
    try:
        b = gb()
        q = (b.get_domestic_quote(symbol) if market.upper() == "KR"
             else b.get_overseas_quote(symbol, exchange))
        return q.to_dict()
    except Exception as e:
        raise HTTPException(502, f"시세 조회 실패: {e}")
