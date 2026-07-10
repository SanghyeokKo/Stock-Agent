"""종목/시장 API — 개별 시세 · 일괄 시세 · 캔들 · 지수."""
import time

from fastapi import APIRouter, HTTPException

from brokers.candles import get_daily_candles
from brokers.market import INDICES, get_index_series, get_index_snapshot

router = APIRouter(prefix="/api/v1", tags=["stocks"])


def _quote_broker():
    try:
        from brokers.factory import get_quote_broker as gb
    except ImportError:
        from brokers.factory import get_broker as gb
    return gb()


@router.get("/stocks/{symbol}/quote")
def quote(symbol: str, market: str = "KR", exchange: str = "NAS"):
    try:
        b = _quote_broker()
        q = (b.get_domestic_quote(symbol) if market.upper() == "KR"
             else b.get_overseas_quote(symbol, exchange))
        return q.to_dict()
    except Exception as e:
        raise HTTPException(502, f"시세 조회 실패: {e}")


@router.get("/stocks/quotes")
def batch_quotes(symbols: str):
    """일괄 시세 — symbols=005930,000660,...  (최대 15개).

    모의투자 API rate limit(초당 2~5회)을 고려해 호출 간 간격을 두고,
    rate limit으로 추정되는 실패는 1회 재시도한다.
    개별 실패는 error 필드로 표기하고 전체는 살린다.
    """
    codes = [s.strip() for s in symbols.split(",") if s.strip()][:15]
    if not codes:
        raise HTTPException(400, "symbols 필요")
    b = _quote_broker()
    is_real_api = hasattr(b, "_get")
    gap = 0.5 if is_real_api else 0     # 호출 간격 (rate limit 완충)

    def fetch(code):
        return b.get_domestic_quote(code).to_dict()

    out = []
    for i, code in enumerate(codes):
        try:
            out.append(fetch(code))
        except Exception as e:
            # rate limit 추정 시 짧게 쉬고 1회 재시도
            if is_real_api:
                time.sleep(0.6)
                try:
                    out.append(fetch(code))
                except Exception as e2:
                    out.append({"symbol": code, "error": str(e2)})
            else:
                out.append({"symbol": code, "error": str(e)})
        if is_real_api and i < len(codes) - 1:
            time.sleep(gap)
    return out


@router.get("/stocks/{symbol}/candles")
def candles(symbol: str, count: int = 100):
    if not (10 <= count <= 300):
        raise HTTPException(400, "count는 10~300 범위")
    try:
        data = get_daily_candles(symbol, count)
        if not data:
            raise HTTPException(404, "캔들 데이터 없음 (종목코드 확인)")
        return data
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"캔들 조회 실패: {e}")


@router.get("/market/indices")
def market_indices():
    """코스피/코스닥/코스피200 스냅샷 + 30일 스파크라인."""
    out = []
    for code in INDICES:
        try:
            snap = get_index_snapshot(code)
            snap["series"] = get_index_series(code, 30)
            out.append(snap)
        except Exception as e:
            out.append({"code": code, "name": INDICES[code], "error": str(e)})
        time.sleep(0.25)
    return out
