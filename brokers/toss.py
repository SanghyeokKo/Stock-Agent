"""토스증권 OpenAPI 어댑터 — 시세 조회 전용.

설계:
- KIS 브로커와 동일한 인터페이스(get_domestic_quote → Quote 객체)를 제공해
  나머지 코드(cycle, signals, api/stocks)를 무수정으로 재사용한다.
- 주문/잔고/체결은 토스가 모의투자를 지원하지 않으므로 담당하지 않는다 (KIS 유지).

토스 API:
- 인증: POST /oauth2/token (Client Credentials, access_token 24시간)
- 현재가: GET /api/v1/prices?symbols=A,B,C (최대 200종목 일괄) — lastPrice만, 등락률 없음
- 캔들:  GET /api/v1/candles?symbol=X&interval=1d&count=N — OHLCV

등락률 처리:
- 현재가 API가 등락률을 주지 않으므로, 전일 종가를 캔들에서 하루 1회 캐싱해
  등락률 = (현재가 - 전일종가) / 전일종가 × 100 로 계산한다.
- 전일 종가는 당일 내내 불변이므로 날짜가 바뀔 때만 갱신한다.
"""
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests

BASE = "https://openapi.tossinvest.com"
KST = timezone(timedelta(hours=9))


@dataclass
class Quote:
    """KIS 브로커의 Quote와 동일한 형태 (price/change_rate/name/to_dict)."""
    symbol: str
    price: float
    change_rate: float | None
    name: str

    def to_dict(self) -> dict:
        return {"symbol": self.symbol, "price": self.price,
                "change_rate": self.change_rate, "name": self.name}


class TossClient:
    """토스증권 시세 클라이언트. get_domestic_quote/get_candles 제공."""

    def __init__(self):
        self.client_id = os.getenv("TOSS_CLIENT_ID", "")
        self.client_secret = os.getenv("TOSS_CLIENT_SECRET", "")
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._prev_close: dict[str, float] = {}     # {symbol: 전일종가}
        self._prev_close_date: str | None = None    # 캐시 날짜(YYYYMMDD)

    # ── 인증 ──────────────────────────────────────────
    def _get_token(self) -> str:
        """OAuth2 액세스 토큰 (만료 60초 전 여유로 재발급)."""
        now = time.time()
        if self._token and now < self._token_exp - 60:
            return self._token
        if not self.client_id or not self.client_secret:
            raise RuntimeError("TOSS_CLIENT_ID/SECRET 미설정")

        resp = requests.post(
            f"{BASE}/oauth2/token",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials",
                  "client_id": self.client_id,
                  "client_secret": self.client_secret},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        self._token_exp = now + int(data.get("expires_in", 86400))
        return self._token

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._get_token()}"}

    # ── 현재가 ────────────────────────────────────────
    def _fetch_prices(self, symbols: list[str]) -> dict[str, float]:
        """여러 종목 현재가 일괄 조회. {symbol: price}."""
        if not symbols:
            return {}
        out: dict[str, float] = {}
        # 토스는 최대 200종목 — 넉넉히 100개씩 끊어 호출
        for i in range(0, len(symbols), 100):
            chunk = symbols[i:i + 100]
            resp = requests.get(
                f"{BASE}/api/v1/prices",
                headers=self._headers(),
                params={"symbols": ",".join(chunk)},
                timeout=10,
            )
            resp.raise_for_status()
            for row in (resp.json().get("result") or []):
                sym = row.get("symbol")
                try:
                    out[sym] = float(row.get("lastPrice"))
                except (TypeError, ValueError):
                    pass
        return out

    # ── 전일 종가 (등락률 계산용, 하루 1회 캐싱) ──────────
    def _ensure_prev_close(self, symbols: list[str]):
        today = datetime.now(KST).strftime("%Y%m%d")
        if self._prev_close_date == today and all(s in self._prev_close for s in symbols):
            return
        if self._prev_close_date != today:
            self._prev_close = {}                    # 날짜 바뀌면 초기화
            self._prev_close_date = today
        for sym in symbols:
            if sym in self._prev_close:
                continue
            try:
                candles = self._fetch_candles(sym, interval="1d", count=2)
                # candles[0]=오늘/최신, [1]=전일. 전일 종가를 기준으로.
                if len(candles) >= 2:
                    self._prev_close[sym] = candles[1]["close"]
                elif candles:
                    self._prev_close[sym] = candles[0]["close"]
            except Exception:
                pass                                  # 못 구하면 등락률 None
            time.sleep(0.2)

    def _calc_change(self, symbol: str, price: float) -> float | None:
        prev = self._prev_close.get(symbol)
        if not prev:
            return None
        return round((price - prev) / prev * 100, 2)

    # ── 종목명 (하이브리드: DB 우선, 없으면 토스 API + DB 캐싱) ──
    def _resolve_names(self, symbols: list[str]) -> dict[str, str]:
        """종목명을 채운다. stock_master(DB) 우선, 없는 것만 토스 API로 조회 후 DB 저장.

        1) DB에서 아는 이름 조회 (빠름)
        2) 모르는 종목만 토스 /api/v1/stocks 로 조회 (최대 200개 일괄)
        3) 새로 안 이름은 stock_master에 upsert → 다음부턴 DB에서 해결
        """
        names: dict[str, str] = {sym: sym for sym in symbols}   # 기본값=코드
        if not symbols:
            return names

        try:
            from db.database import SessionLocal
            from db.models import StockMaster
        except Exception:
            return names   # DB 없으면 코드 그대로

        unknown: list[str] = []
        with SessionLocal() as s:
            rows = (s.query(StockMaster)
                     .filter(StockMaster.symbol.in_(symbols)).all())
            known = {r.symbol: r.name for r in rows}
            for sym in symbols:
                if sym in known and known[sym]:
                    names[sym] = known[sym]
                else:
                    unknown.append(sym)

        if not unknown:
            return names

        # DB에 없는 종목만 토스 API로 조회
        try:
            fetched = self._fetch_stock_info(unknown)   # {symbol: {name, market}}
        except Exception:
            fetched = {}

        if fetched:
            with SessionLocal() as s:
                for sym, info in fetched.items():
                    nm = info.get("name") or sym
                    names[sym] = nm
                    row = s.get(StockMaster, sym)
                    if row:
                        if not row.name or row.name == sym:
                            row.name = nm
                    else:
                        s.add(StockMaster(symbol=sym, name=nm,
                                          market=info.get("market", "KOSPI"),
                                          is_tradable=True))
                s.commit()
        return names

    def _fetch_stock_info(self, symbols: list[str]) -> dict[str, dict]:
        """토스 종목 기본정보 조회 → {symbol: {name, englishName, market}}."""
        out: dict[str, dict] = {}
        for i in range(0, len(symbols), 100):
            chunk = symbols[i:i + 100]
            resp = requests.get(
                f"{BASE}/api/v1/stocks",
                headers=self._headers(),
                params={"symbols": ",".join(chunk)},
                timeout=10,
            )
            resp.raise_for_status()
            for row in (resp.json().get("result") or []):
                sym = row.get("symbol")
                if sym:
                    out[sym] = {"name": row.get("name"),
                                "englishName": row.get("englishName"),
                                "market": row.get("market", "KOSPI")}
        return out

    # ── 공개 인터페이스 (KIS와 동일) ──────────────────────
    def get_domestic_quote(self, symbol: str) -> Quote:
        prices = self._fetch_prices([symbol])
        price = prices.get(symbol)
        if price is None:
            raise RuntimeError(f"토스 시세 없음: {symbol}")
        self._ensure_prev_close([symbol])
        name = self._resolve_names([symbol]).get(symbol, symbol)
        return Quote(symbol=symbol, price=price,
                     change_rate=self._calc_change(symbol, price),
                     name=name)

    def get_quotes_batch(self, symbols: list[str]) -> dict[str, dict]:
        """여러 종목 시세 일괄 (현재가 일괄 + 등락률 + 종목명). cycle/market에서 사용."""
        prices = self._fetch_prices(symbols)
        syms = list(prices.keys())
        self._ensure_prev_close(syms)
        names = self._resolve_names(syms)
        return {
            sym: {"price": price,
                  "change_rate": self._calc_change(sym, price),
                  "name": names.get(sym, sym)}
            for sym, price in prices.items()
        }

    # ── 캔들 ──────────────────────────────────────────
    def _fetch_candles(self, symbol: str, interval: str = "1d",
                       count: int = 120) -> list[dict]:
        resp = requests.get(
            f"{BASE}/api/v1/candles",
            headers=self._headers(),
            params={"symbol": symbol, "interval": interval, "count": count},
            timeout=10,
        )
        resp.raise_for_status()
        result = resp.json().get("result") or {}
        rows = result.get("candles") or []
        out = []
        for r in rows:
            try:
                ts = r.get("timestamp") or ""
                # lightweight-charts는 'YYYY-MM-DD' 또는 unix초를 기대.
                # 토스는 '2026-07-15T00:00:00.000+09:00' → 날짜부만 사용.
                date_only = ts[:10] if len(ts) >= 10 else ts
                out.append({
                    "time": date_only,
                    "open": float(r.get("openPrice")),
                    "high": float(r.get("highPrice")),
                    "low": float(r.get("lowPrice")),
                    "close": float(r.get("closePrice")),
                    "volume": float(r.get("volume") or 0),
                })
            except (TypeError, ValueError):
                continue
        return out

    def get_candles(self, symbol: str, count: int = 120) -> list[dict]:
        """일봉 캔들 (오래된 → 최신 순으로 정렬해 반환 — 차트용)."""
        candles = self._fetch_candles(symbol, interval="1d", count=count)
        # 토스는 최신순 → 차트는 과거순이 필요하므로 뒤집는다
        candles.sort(key=lambda c: c["time"])
        return candles

    # ── KIS 호환용 메서드 (있으면 폴백 코드가 활용) ──────
    def _get(self, *args, **kwargs):
        raise NotImplementedError("토스는 시세 전용 — 주문/잔고는 KIS 사용")

    # ── 랭킹 (종목 발굴 유니버스) ──────────────────────
    def get_ranking(self, ranking_type: str = "MARKET_TRADING_AMOUNT",
                    market: str = "KR", duration: str = "realtime",
                    count: int = 50, exclude_caution: bool = True) -> list[dict]:
        """주식 랭킹 조회.

        ranking_type:
          MARKET_TRADING_AMOUNT  거래대금 상위 (기본 — 발굴에 가장 유용)
          MARKET_TRADING_VOLUME  거래량 상위
          TOP_GAINERS            급상승 (duration=realtime 미지원 → 1d 사용)
          TOP_LOSERS             급하락 (동일)
        반환: [{rank, symbol, price, change_rate, trading_amount}]
        """
        # TOP_GAINERS/LOSERS는 realtime 미지원 → 1d로 자동 대체
        if ranking_type in ("TOP_GAINERS", "TOP_LOSERS") and duration == "realtime":
            duration = "1d"

        resp = requests.get(
            f"{BASE}/api/v1/rankings",
            headers=self._headers(),
            params={"type": ranking_type, "marketCountry": market,
                    "duration": duration, "count": min(count, 100),
                    "excludeInvestmentCaution": str(exclude_caution).lower()},
            timeout=10,
        )
        resp.raise_for_status()
        result = resp.json().get("result") or {}
        out = []
        for r in (result.get("rankings") or []):
            price_obj = r.get("price") or {}
            try:
                last = float(price_obj.get("lastPrice"))
            except (TypeError, ValueError):
                continue
            cr = price_obj.get("changeRate")
            change_rate = round(float(cr) * 100, 2) if cr not in (None, "") else None
            out.append({
                "rank": r.get("rank"),
                "symbol": r.get("symbol"),
                "price": last,
                "change_rate": change_rate,          # 이미 % 단위로 변환
                "trading_amount": float(r.get("tradingAmount") or 0),
            })
        return out

    # ── 시장 지표 (코스피/코스닥 지수) ──────────────────
    def get_market_indices(self, symbols: list[str] | None = None) -> dict[str, dict]:
        """국내 지수 현재가 + 등락률.

        등락률: 응답에 changeRate/basePrice가 있으면 사용,
                없으면 지표 캔들(1d 2개)로 전일 대비 계산.
        """
        symbols = symbols or ["KOSPI", "KOSDAQ"]
        try:
            resp = requests.get(
                f"{BASE}/api/v1/market-indicators/prices",
                headers=self._headers(),
                params={"symbols": ",".join(symbols)},
                timeout=10,
            )
            resp.raise_for_status()
            rows = resp.json().get("result") or []
        except Exception:
            rows = []

        out = {}
        for row in rows:
            sym = row.get("symbol")
            try:
                price = float(row.get("lastPrice"))
            except (TypeError, ValueError):
                continue
            change = None
            cr = row.get("changeRate")
            if cr not in (None, ""):
                change = round(float(cr) * 100, 2)
            else:
                base = row.get("basePrice")
                if base not in (None, "") and float(base) != 0:
                    change = round((price - float(base)) / float(base) * 100, 2)
            out[sym] = {"price": price, "change_rate": change}

        # 등락률이 비어 있으면 지표 캔들로 보강 (실패 사유는 _debug에 남김)
        for sym in list(out.keys()):
            if out[sym]["change_rate"] is None:
                prev, err = self._index_prev_close(sym)
                if prev:
                    out[sym]["change_rate"] = round(
                        (out[sym]["price"] - prev) / prev * 100, 2)
                elif err:
                    out[sym]["_debug_error"] = err   # 진단용 — 정상 사용시엔 무시됨
        return out

    def _index_prev_close(self, symbol: str) -> tuple[float | None, str | None]:
        """지표 캔들에서 전일 종가. 반환: (전일종가 또는 None, 에러메시지 또는 None).

        경로: GET /api/v1/market-indicators/{symbol}/candles (symbol은 path 파라미터).
        """
        try:
            resp = requests.get(
                f"{BASE}/api/v1/market-indicators/{symbol}/candles",
                headers=self._headers(),
                params={"interval": "1d", "count": 2},
                timeout=10,
            )
            if resp.status_code != 200:
                return None, f"HTTP {resp.status_code}: {resp.text[:200]}"
            result = resp.json().get("result") or {}
            rows = result.get("candles") or []
            # 최신순 → [0]=오늘/최신, [1]=전일
            if len(rows) >= 2:
                return float(rows[1].get("closePrice")), None
            elif rows:
                return float(rows[0].get("closePrice")), None
            return None, "candles 빈 배열"
        except Exception as e:
            return None, str(e)

    def get_kospi_change_pct(self) -> float | None:
        """코스피 당일 등락률(%) — market_daily_change_pct 용."""
        try:
            idx = self.get_market_indices(["KOSPI"])
            return (idx.get("KOSPI") or {}).get("change_rate")
        except Exception:
            return None
