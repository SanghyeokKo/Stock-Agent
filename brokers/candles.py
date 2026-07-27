"""일봉 캔들 조회 — KIS TR: FHKST03010100 (국내주식 기간별 시세).

브로커 추상화를 깨지 않기 위해 duck-typing으로 분기:
- KIS 클라이언트(_get 보유) → 실제 TR 호출
- 그 외(mock 등) → yfinance → 실패 시 결정적 합성 데이터 (그래프 개발용)
반환 형식(모든 경로 동일): [{time:'YYYY-MM-DD', open, high, low, close, volume}]
"""
from datetime import datetime, timedelta


def get_daily_candles(symbol: str, count: int = 100) -> list[dict]:
    try:
        from brokers.factory import get_quote_broker
        broker = get_quote_broker()
    except ImportError:
        from brokers.factory import get_broker
        broker = get_broker()

    if hasattr(broker, "_get"):                    # KIS 어댑터
        return _kis_candles(broker, symbol, count)
    return _fallback_candles(symbol, count)


def _kis_candles(broker, symbol: str, count: int) -> list[dict]:
    end = datetime.now()
    start = end - timedelta(days=int(count * 1.6) + 10)   # 휴장일 여유
    body = broker._get(
        "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
        tr_id="FHKST03010100",
        params={
            "FID_COND_MRKT_DIV_CODE": "J",
            "FID_INPUT_ISCD": symbol,
            "FID_INPUT_DATE_1": start.strftime("%Y%m%d"),
            "FID_INPUT_DATE_2": end.strftime("%Y%m%d"),
            "FID_PERIOD_DIV_CODE": "D",
            "FID_ORG_ADJ_PRC": "0",               # 수정주가
        },
    )
    rows = body.get("output2") or []
    candles = []
    for r in rows:
        d = r.get("stck_bsop_date")
        if not d or not r.get("stck_clpr"):
            continue
        candles.append({
            "time": f"{d[:4]}-{d[4:6]}-{d[6:]}",
            "open": float(r["stck_oprc"]),
            "high": float(r["stck_hgpr"]),
            "low": float(r["stck_lwpr"]),
            "close": float(r["stck_clpr"]),
            "volume": float(r.get("acml_vol", 0)),
        })
    candles.sort(key=lambda c: c["time"])          # lightweight-charts는 오름차순 요구
    return candles[-count:]


def _fallback_candles(symbol: str, count: int) -> list[dict]:
    # 1차: yfinance
    try:
        import yfinance as yf
        hist = yf.Ticker(f"{symbol}.KS").history(period=f"{count + 30}d")
        out = [{
            "time": idx.strftime("%Y-%m-%d"),
            "open": float(row["Open"]), "high": float(row["High"]),
            "low": float(row["Low"]), "close": float(row["Close"]),
            "volume": float(row["Volume"]),
        } for idx, row in hist.iterrows()]
        if out:
            return out[-count:]
    except Exception:
        pass
    # 2차: 결정적 합성 랜덤워크 (네트워크 차단 환경에서도 차트 개발 가능)
    import random
    rng = random.Random(symbol)                    # 종목별 시드 고정 → 재현 가능
    price = 50_000 + rng.random() * 100_000
    out, day = [], datetime.now() - timedelta(days=count)
    for _ in range(count):
        day += timedelta(days=1)
        if day.weekday() >= 5:
            continue
        chg = rng.uniform(-0.03, 0.03)
        o = price
        c = price * (1 + chg)
        hi, lo = max(o, c) * (1 + rng.uniform(0, 0.01)), min(o, c) * (1 - rng.uniform(0, 0.01))
        out.append({"time": day.strftime("%Y-%m-%d"), "open": round(o), "high": round(hi),
                    "low": round(lo), "close": round(c), "volume": rng.randint(1e5, 5e6)})
        price = c
    return out
