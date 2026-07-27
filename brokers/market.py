"""시장 지수 스냅샷 + 스파크라인 시계열.

KIS TR:
- 지수 현재가: FHPUP02100000 (/uapi/domestic-stock/v1/quotations/inquire-index-price)
- 지수 일별:   FHKUP03500100 (/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice)
mock 폴백: 결정적 합성 시계열 (개발/장외 시간에도 UI 확인 가능)
"""
from datetime import datetime, timedelta

INDICES = {"0001": "코스피", "1001": "코스닥", "2001": "코스피200"}


def _broker():
    try:
        from brokers.factory import get_quote_broker
        return get_quote_broker()
    except ImportError:
        from brokers.factory import get_broker
        return get_broker()


def get_index_snapshot(code: str) -> dict:
    b = _broker()
    if hasattr(b, "_get"):
        body = b._get(
            "/uapi/domestic-stock/v1/quotations/inquire-index-price",
            tr_id="FHPUP02100000",
            params={"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": code},
        )
        out = body["output"]
        return {
            "code": code, "name": INDICES.get(code, code),
            "value": float(out["bstp_nmix_prpr"]),
            "change": float(out.get("bstp_nmix_prdy_vrss", 0)),
            "change_rate": float(out.get("bstp_nmix_prdy_ctrt", 0)),
        }
    return _mock_snapshot(code)


def get_index_series(code: str, count: int = 30) -> list[dict]:
    """스파크라인용 일별 종가. 반환: [{time, value}] 오름차순."""
    b = _broker()
    if hasattr(b, "_get"):
        end = datetime.now()
        start = end - timedelta(days=int(count * 1.6) + 10)
        body = b._get(
            "/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice",
            tr_id="FHKUP03500100",
            params={
                "FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": code,
                "FID_INPUT_DATE_1": start.strftime("%Y%m%d"),
                "FID_INPUT_DATE_2": end.strftime("%Y%m%d"),
                "FID_PERIOD_DIV_CODE": "D",
            },
        )
        rows = body.get("output2") or []
        series = [
            {"time": f"{r['stck_bsop_date'][:4]}-{r['stck_bsop_date'][4:6]}-{r['stck_bsop_date'][6:]}",
             "value": float(r["bstp_nmix_prpr"])}
            for r in rows if r.get("stck_bsop_date") and r.get("bstp_nmix_prpr")
        ]
        series.sort(key=lambda x: x["time"])
        return series[-count:]
    return _mock_series(code, count)


# ── mock 폴백 ──────────────────────────────────────
def _mock_snapshot(code: str) -> dict:
    base = {"0001": 2650.0, "1001": 870.0, "2001": 355.0}.get(code, 1000.0)
    return {"code": code, "name": INDICES.get(code, code),
            "value": base, "change": base * 0.004, "change_rate": 0.4}


def _mock_series(code: str, count: int) -> list[dict]:
    import random
    rng = random.Random(f"idx-{code}")
    v = {"0001": 2650.0, "1001": 870.0, "2001": 355.0}.get(code, 1000.0) * 0.95
    out, day = [], datetime.now() - timedelta(days=count + 10)
    while len(out) < count:
        day += timedelta(days=1)
        if day.weekday() >= 5:
            continue
        v *= 1 + rng.uniform(-0.012, 0.014)
        out.append({"time": day.strftime("%Y-%m-%d"), "value": round(v, 2)})
    return out
