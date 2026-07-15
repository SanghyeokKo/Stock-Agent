"""토스증권 연결 진단 — 토큰 발급/시세/캔들이 실제로 되는지 확인."""
from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/diagnose", tags=["diagnose"])


@router.get("/toss")
def diagnose_toss():
    """토스 OpenAPI 3종 테스트: 토큰 → 현재가 → 캔들."""
    result = {"token": None, "prices": None, "candles": None, "errors": []}
    try:
        from brokers.toss import TossClient
        c = TossClient()
    except Exception as e:
        return {"ok": False, "errors": [f"클라이언트 생성 실패: {e}"]}

    # 1) 토큰 발급
    try:
        token = c._get_token()
        result["token"] = f"발급 성공 (…{token[-8:]})" if token else "빈 토큰"
    except Exception as e:
        result["errors"].append(f"토큰 발급 실패: {e}")
        return {"ok": False, **result}

    # 2) 현재가 (삼성전자/SK하이닉스)
    try:
        prices = c._fetch_prices(["005930", "000660"])
        result["prices"] = prices
    except Exception as e:
        result["errors"].append(f"현재가 조회 실패: {e}")

    # 3) 캔들 (삼성전자 5봉) + 등락률 계산
    try:
        candles = c.get_candles("005930", count=5)
        result["candles"] = {"count": len(candles),
                             "latest": candles[-1] if candles else None}
        q = c.get_domestic_quote("005930")
        result["quote_sample"] = q.to_dict()
    except Exception as e:
        result["errors"].append(f"캔들/등락률 실패: {e}")

    # 4) 종목명 조회 (하이브리드)
    try:
        names = c._resolve_names(["005930", "000660"])
        result["names"] = names
    except Exception as e:
        result["errors"].append(f"종목명 조회 실패: {e}")

    return {"ok": not result["errors"], **result}
