"""재무지표 조회 — PER/PBR/EPS/BPS/ROE + 업종 평균 대비 PER.

KIS TR:
- 주식기본조회: CTPF1002R  (/uapi/domestic-stock/v1/quotations/search-stock-info)
  → 업종코드, BPS, EPS 등 기본 정보
- 현재가 시세: FHKST01010100 (/uapi/domestic-stock/v1/quotations/inquire-price)
  → output에 per, pbr, eps, bps 포함 (별도 TR 없이 시세 조회에서 획득 가능)

설계 원칙:
- 지표를 못 구하면 None. 절대 추정치를 지어내지 않는다.
- 업종 평균 PER은 표본이 부족하면 None (per_vs_sector 규칙이 미발동 → 보수적)
"""
import time
from functools import lru_cache
from typing import Optional


def _broker():
    """재무지표(PER/PBR/EPS/BPS)는 KIS TR로만 조회 가능 → 항상 주문 브로커(KIS).

    시세는 토스로 옮겼지만 재무지표는 KIS에만 있다.
    get_quote_broker()를 쓰면 TossClient가 반환되어 조회가 전부 실패한다.
    """
    from brokers import factory
    for name in ("get_order_broker", "get_broker"):
        fn = getattr(factory, name, None)
        if fn:
            return fn()
    raise RuntimeError("brokers.factory에 get_broker/get_order_broker가 없음")


def _f(v) -> Optional[float]:
    """KIS 응답의 문자열 숫자를 float으로. 빈 값/0은 None으로 (0 PER은 무의미)."""
    try:
        x = float(v)
        return x if x != 0 else None
    except (TypeError, ValueError):
        return None


def get_fundamentals(symbol: str) -> dict:
    """단일 종목의 밸류에이션 지표. 실패 시 모든 값 None (규칙 미발동 → 안전)."""
    empty = {"per": None, "pbr": None, "eps": None, "bps": None, "roe": None,
             "sector_code": None, "market_cap": None}
    b = _broker()
    if not hasattr(b, "_get"):                 # mock 브로커
        return empty

    try:
        body = b._get(
            "/uapi/domestic-stock/v1/quotations/inquire-price",
            tr_id="FHKST01010100",
            params={"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol},
        )
        out = body.get("output") or {}
    except Exception:
        return empty

    per, pbr = _f(out.get("per")), _f(out.get("pbr"))
    eps, bps = _f(out.get("eps")), _f(out.get("bps"))
    # ROE 근사: EPS/BPS × 100 (KIS가 ROE를 직접 주지 않으므로 파생 계산)
    roe = round(eps / bps * 100, 2) if (eps and bps) else None

    return {
        "per": per, "pbr": pbr, "eps": eps, "bps": bps, "roe": roe,
        "sector_code": out.get("bstp_kor_isnm") or None,   # 업종명
        "market_cap": _f(out.get("hts_avls")),             # 시가총액(억)
    }


def get_fundamentals_batch(symbols: list[str]) -> dict[str, dict]:
    """여러 종목의 지표 (rate limit 완충 포함)."""
    b = _broker()
    is_real = hasattr(b, "_get")
    out = {}
    for i, sym in enumerate(symbols):
        out[sym] = get_fundamentals(sym)
        if is_real and i < len(symbols) - 1:
            time.sleep(0.35)
    return out


@lru_cache(maxsize=64)
def _sector_per_cached(sector: str, ttl_bucket: int) -> Optional[float]:
    """업종 평균 PER — 같은 업종 종목들의 PER 중앙값.

    ttl_bucket은 시간 기반 캐시 무효화용 (1시간 단위).
    표본이 3개 미만이면 None (신뢰할 수 없는 평균을 만들지 않는다).
    """
    from db.database import SessionLocal
    from db.models import StockMaster

    with SessionLocal() as s:
        peers = (s.query(StockMaster)
                  .filter_by(sector=sector, is_tradable=True)
                  .limit(12).all())
        codes = [p.symbol for p in peers]
    if len(codes) < 3:
        return None

    pers = []
    for c in codes:
        f = get_fundamentals(c)
        if f["per"] and 0 < f["per"] < 200:      # 이상치 제외
            pers.append(f["per"])
        time.sleep(0.35)
    if len(pers) < 3:
        return None
    pers.sort()
    return round(pers[len(pers) // 2], 2)        # 중앙값 (평균보다 이상치에 강건)


def get_sector_per(sector: Optional[str]) -> Optional[float]:
    if not sector:
        return None
    bucket = int(time.time() // 3600)             # 1시간 캐시
    return _sector_per_cached(sector, bucket)
