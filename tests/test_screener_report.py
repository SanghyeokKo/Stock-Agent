"""스크리닝 단계별 집계 — '후보 0건'의 원인이 구분되는지 검증.

회귀 대상 (8/10 발굴 0건):
  토스 403 → ① _universe가 조용히 종목코드순 폴백(거래대금 상위가 아님)
              ② screen이 get_quote_broker()를 직접 써서 전 종목 시세 실패
  둘 다 '스크리닝 통과 후보 없음' 한 문구로 덮여 등락 필터 탓으로 보였다.

네트워크·DB 없이 순수 로직만 테스트한다.
"""
import discovery.screener as screener
from discovery.discover import _no_candidate_note
from discovery.screener import (
    DROP_HELD, DROP_NO_FUND, DROP_PLUNGE, DROP_QUOTE, DROP_SURGE,
    UNIVERSE_FALLBACK, UNIVERSE_RANKING, ScreenCriteria, ScreenReport, screen,
)

UNIVERSE = [("000020", "동화약품"), ("005930", "삼성전자"), ("035720", "카카오")]


def _quotes(monkeypatch, table, source="quote_broker"):
    """get_quote_resilient을 대체 — {symbol: (price, change)} 또는 {symbol: None}."""
    def fake(symbol, skip_quote_broker=False):
        v = table.get(symbol)
        if v is None:
            return {"price": None, "change_rate": None, "name": symbol,
                    "source": None, "error": "quote_broker: 403 Forbidden"}
        return {"price": v[0], "change_rate": v[1], "name": symbol,
                "source": source, "error": None}
    monkeypatch.setattr("brokers.quotes.get_quote_resilient", fake)


def _fundamentals(monkeypatch, table):
    monkeypatch.setattr("brokers.fundamentals.get_fundamentals",
                        lambda sym: table.get(sym, {}))


def _run(monkeypatch, quotes, funds=None, criteria=None, held=None,
         source="quote_broker"):
    _quotes(monkeypatch, quotes, source=source)
    _fundamentals(monkeypatch, funds or {})
    return screen(criteria or ScreenCriteria(), held_symbols=held or set(),
                  universe=UNIVERSE, pause=0)


# ── 시세 실패가 '필터 탈락'으로 위장되지 않는다 ──────
def test_시세_전멸은_필터_탈락과_구분된다(monkeypatch):
    _, r = _run(monkeypatch, {})
    assert r.scanned == 3
    assert r.dropped[DROP_QUOTE] == 3
    assert r.quote_errors["000020"].startswith("quote_broker")
    assert DROP_SURGE not in r.dropped        # 필터는 평가조차 되지 않았다


def test_시세_전멸이면_note가_수집_실패라고_말한다():
    r = ScreenReport(universe_source=UNIVERSE_RANKING, universe_count=3, scanned=3)
    r.dropped[DROP_QUOTE] = 3
    assert "전멸" in _no_candidate_note(r)


def test_KIS_폴백으로_받은_종목_수가_기록된다(monkeypatch):
    """토스가 죽어도 발굴이 계속되는지 — 원칙 5가 발굴에도 적용되는가."""
    cands, r = _run(monkeypatch,
                    {"005930": (70000, 1.0)},
                    {"005930": {"per": 12.0, "pbr": 1.2}},
                    source="order_broker_fallback")
    assert [c.symbol for c in cands] == ["005930"]
    assert r.quote_fallback == 1


# ── 유니버스 열화가 드러난다 ─────────────────────────
def test_랭킹_실패로_폴백하면_사유가_남는다(monkeypatch):
    class _Broker:
        def get_ranking(self, **_kw):
            raise RuntimeError("403 Forbidden")

    monkeypatch.setattr("brokers.factory.get_quote_broker", lambda: _Broker())
    monkeypatch.setattr(screener, "SessionLocal", _fake_session([]))

    r = ScreenReport()
    screener._universe(ScreenCriteria(), report=r)
    assert r.universe_source == UNIVERSE_FALLBACK
    assert r.universe_degraded
    assert "403" in r.universe_error


def test_유니버스_열화가_note에_먼저_나온다():
    """필터 탓으로 읽히면 안 된다 — 애초에 엉뚱한 종목을 본 것이다."""
    r = ScreenReport(universe_source=UNIVERSE_FALLBACK, universe_count=40,
                     universe_error="HTTPError: 403", scanned=40)
    r.dropped[DROP_QUOTE] = 40
    note = _no_candidate_note(r)
    assert "유니버스 이상" in note and "403" in note


def test_랭킹이_되면_열화로_보지_않는다(monkeypatch):
    class _Broker:
        def get_ranking(self, **_kw):
            return [{"symbol": "005930"}, {"symbol": "000660"}]

    monkeypatch.setattr("brokers.factory.get_quote_broker", lambda: _Broker())
    monkeypatch.setattr(screener, "_resolve_universe_names",
                        lambda syms: {s: s for s in syms})

    r = ScreenReport()
    pool = screener._universe(ScreenCriteria(), report=r)
    assert [s for s, _ in pool] == ["005930", "000660"]
    assert r.universe_source == UNIVERSE_RANKING
    assert not r.universe_degraded
    assert r.universe_error is None


# ── 필터별 집계 ──────────────────────────────────────
def test_등락_필터_탈락이_사유별로_집계된다(monkeypatch):
    _, r = _run(monkeypatch, {
        "000020": (10000, 8.5),      # 급등 (+5% 초과)
        "005930": (70000, -12.0),    # 급락 (-10% 미만)
        "035720": (40000, 1.0),      # 통과 → 재무지표 없음으로 탈락
    })
    assert r.dropped[DROP_SURGE] == 1
    assert r.dropped[DROP_PLUNGE] == 1
    assert r.dropped[DROP_NO_FUND] == 1
    assert "8.50%" in r.samples[DROP_SURGE][0]


def test_종목명은_마스터_이름을_쓴다(monkeypatch):
    """KIS 시세의 name은 업종명이라 '동화약품'이 '제약'이 된다.

    이 이름이 발굴 뉴스 검색어로 그대로 쓰여('제약 주가') 근거가 통째로 엉뚱해진다.
    """
    def fake(symbol, skip_quote_broker=False):
        return {"price": 5210, "change_rate": 2.36, "name": "제약",
                "source": "order_broker_fallback", "error": None}

    monkeypatch.setattr("brokers.quotes.get_quote_resilient", fake)
    _fundamentals(monkeypatch, {"000020": {"per": 16.75, "pbr": 0.38}})

    cands, _ = screen(ScreenCriteria(), universe=[("000020", "동화약품")], pause=0)
    assert cands[0].name == "동화약품"


def test_마스터에_이름이_없으면_시세_이름이라도_쓴다(monkeypatch):
    _quotes(monkeypatch, {"000020": (5210, 2.36)})
    _fundamentals(monkeypatch, {"000020": {"per": 16.75, "pbr": 0.38}})
    cands, _ = screen(ScreenCriteria(), universe=[("000020", "000020")], pause=0)
    assert cands[0].name == "000020"


def test_보유_종목은_스캔에_포함되지_않는다(monkeypatch):
    c = ScreenCriteria()
    c.exclude_held = True
    _, r = _run(monkeypatch, {"000020": (10000, 1.0), "035720": (40000, 1.0)},
                criteria=c, held={"005930"})
    assert r.dropped[DROP_HELD] == 1
    assert r.scanned == 2            # 보유 종목은 조회조차 하지 않는다


def test_조기_종료하면_미조회임을_표시한다(monkeypatch):
    c = ScreenCriteria(max_candidates=1)
    cands, r = _run(monkeypatch,
                    {"000020": (10000, 1.0), "005930": (70000, 1.0),
                     "035720": (40000, 1.0)},
                    {s: {"per": 10.0, "pbr": 1.0} for s, _ in UNIVERSE},
                    criteria=c)
    assert len(cands) == 1
    assert r.stopped_early
    assert r.scanned == 1            # 나머지는 탈락이 아니라 미조회다


def test_정상_통과는_note가_필터_탓임을_말한다():
    r = ScreenReport(universe_source=UNIVERSE_RANKING, universe_count=40, scanned=40)
    r.dropped[DROP_SURGE] = 30
    r.dropped[DROP_NO_FUND] = 10
    note = _no_candidate_note(r)
    assert "스캔 40종목" in note and "급등" in note


def _fake_session(rows):
    class _Q:
        def filter_by(self, **_kw):
            return self

        def order_by(self, *_a):
            return self

        def limit(self, _n):
            return self

        def all(self):
            return rows

    class _S:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def query(self, *_a):
            return _Q()

    return lambda: _S()
