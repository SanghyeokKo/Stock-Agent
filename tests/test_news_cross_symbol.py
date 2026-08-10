"""종목 간 뉴스 중복 — 두 종목을 함께 다룬 기사가 양쪽 근거를 잠식하지 않는지 검증.

회귀 대상: 같은 헤드라인이 005930·000660 양쪽 인용 목록에 그대로 중복 등장한 문제(3회).
  8/6 "삼성전자 6%↓ SK하이닉스 10%↓…" / 8/7 "美 반도체 혼조…"
  8/10 "목표주가 차이 SK하이닉스 3배, 삼성전자 2배…"

시황 필터(8/5 개선)와는 다른 유형이다 — 제목에 종목명이 있으니 시황 판정은 정상 통과한다.
네트워크 없이 순수 함수만 테스트한다.
"""
import brokers.news as news
from brokers.news import (
    _demote, _select_across_symbols, _shared_keys, _title_key,
)
from strategy.analysis import _number_news, _shared_evidence_conflicts


def _item(title, name="", url="https://hankyung.com/x"):
    return {
        "title": title, "content": "", "url": url, "published_at": "",
        "name_in_title": True, "is_market_wide": False,
        "dedupe_key": _title_key(title), "shared_with": [],
    }


SHARED = "목표주가 차이 SK하이닉스 3배, 삼성전자 2배"


# ── 중복 키 판정 ──────────────────────────────────────
def test_언론사가_달라도_같은_제목이면_같은_기사로_본다():
    a = _title_key("[속보] 美 반도체 혼조… 삼성전자·SK하이닉스 동반 하락")
    b = _title_key("[속보]美 반도체 혼조…삼성전자·SK하이닉스 동반 하락")
    assert a == b


def test_둘_이상_종목에_뽑힌_기사만_공유로_본다():
    selected = {
        "005930": [_item(SHARED), _item("삼성전자, HBM4 양산")],
        "000660": [_item(SHARED), _item("SK하이닉스, 신규 팹 착공")],
        "105560": [_item("KB금융 자사주 소각")],
    }
    assert _shared_keys(selected) == {_title_key(SHARED)}


# ── 후순위 밀기 ───────────────────────────────────────
def test_공유_기사는_뒤로_밀리고_나머지_순서는_유지된다():
    pool = [_item(SHARED), _item("삼성전자, HBM4 양산"), _item("삼성전자, 파운드리 수주")]
    out = _demote(pool, {_title_key(SHARED)})
    assert [i["title"] for i in out] == [
        "삼성전자, HBM4 양산", "삼성전자, 파운드리 수주", SHARED]


def test_대체할_고유_기사가_있으면_공유_기사가_빠진다():
    """양쪽 다 고유 기사가 넉넉하면 공유 기사는 자리를 내준다 = 근거 잠식 해소."""
    pools = {
        "005930": [_item(SHARED), _item("삼성전자 A"), _item("삼성전자 B"),
                   _item("삼성전자 C")],
        "000660": [_item(SHARED), _item("하이닉스 A"), _item("하이닉스 B"),
                   _item("하이닉스 C")],
    }
    out = _batch_select(pools)
    for sym, items in out.items():
        assert SHARED not in [i["title"] for i in items], sym
        assert len(items) == 3      # 빈칸이 생기지 않는다


def test_대체할_기사가_없으면_공유_기사를_그대로_쓴다():
    """배제가 아니라 후순위다 — 두 종목을 실제로 다룬 기사는 양쪽 모두에 유효한 근거."""
    pools = {"005930": [_item(SHARED)], "000660": [_item(SHARED)]}
    out = _batch_select(pools)
    assert [i["title"] for i in out["005930"]] == [SHARED]
    assert [i["title"] for i in out["000660"]] == [SHARED]


def test_한쪽만_기사가_부족하면_부족한_쪽이_공유_기사를_갖는다():
    pools = {
        "005930": [_item(SHARED), _item("삼성전자 A"), _item("삼성전자 B"),
                   _item("삼성전자 C")],
        "000660": [_item(SHARED)],
    }
    out = _batch_select(pools)
    assert SHARED not in [i["title"] for i in out["005930"]]
    assert SHARED in [i["title"] for i in out["000660"]]


def test_수집_순서가_결과를_바꾸지_않는다():
    """dict 순서가 '어느 종목이 근거를 갖는가'를 정하면 안 된다."""
    a = {"005930": [_item(SHARED), _item("삼성전자 A")],
         "000660": [_item(SHARED), _item("하이닉스 A")]}
    b = {"000660": [_item(SHARED), _item("하이닉스 A")],
         "005930": [_item(SHARED), _item("삼성전자 A")]}
    ra, rb = _batch_select(a), _batch_select(b)
    for sym in ("005930", "000660"):
        assert [i["title"] for i in ra[sym]] == [i["title"] for i in rb[sym]]


def _batch_select(pools, display=3):
    """운영 경로와 같은 선택 함수를 쓴다 (네트워크 단계만 뺀 것)."""
    return _select_across_symbols(pools, display)


def test_남은_공유_기사에는_상대_종목이_표시된다():
    out = _batch_select({"005930": [_item(SHARED)], "000660": [_item(SHARED)]})
    assert out["005930"][0]["shared_with"] == ["000660"]
    assert out["000660"][0]["shared_with"] == ["005930"]


# ── 프롬프트 번호 부여 ────────────────────────────────
def test_공유_기사는_번호를_하나만_받고_종목이_합쳐진다():
    """번호가 갈리면 LLM이 서로 다른 두 기사로 읽어 반복을 근거 보강으로 오인한다."""
    numbered = _number_news(
        ["005930", "000660"],
        {"005930": [_item(SHARED), _item("삼성전자 A")],
         "000660": [_item(SHARED), _item("하이닉스 A")]},
    )
    assert len(numbered) == 3
    shared = [v for v in numbered.values() if v["title"] == SHARED]
    assert len(shared) == 1
    assert shared[0]["symbols"] == ["005930", "000660"]


def test_고유_기사는_한_종목만_달고_번호가_순서대로_붙는다():
    numbered = _number_news(
        ["005930", "000660"],
        {"005930": [_item("삼성전자 A")], "000660": [_item("하이닉스 A")]},
    )
    assert list(numbered) == ["N1", "N2"]
    assert numbered["N1"]["symbols"] == ["005930"]
    assert numbered["N2"]["symbols"] == ["000660"]


# ── 같은 근거, 반대 감성 ──────────────────────────────
def _stock(symbol, sentiment, ids):
    return {"symbol": symbol, "sentiment": sentiment, "evidence_ids": ids}


def test_같은_기사에_반대_감성이면_기록된다():
    numbered = {"N1": {"title": SHARED, "symbols": ["005930", "000660"]}}
    conflicts = _shared_evidence_conflicts(
        [_stock("000660", 0.6, ["N1"]), _stock("005930", -0.5, ["N1"])], numbered)
    assert len(conflicts) == 1
    assert conflicts[0]["news_id"] == "N1"
    assert conflicts[0]["sentiments"] == {"000660": 0.6, "005930": -0.5}


def test_같은_방향이면_기록하지_않는다():
    numbered = {"N1": {"title": SHARED, "symbols": ["005930", "000660"]}}
    assert _shared_evidence_conflicts(
        [_stock("000660", 0.6, ["N1"]), _stock("005930", 0.3, ["N1"])], numbered) == []


def test_중립끼리의_부호_차이는_기록하지_않는다():
    """+0.05/-0.03 같은 노이즈까지 띄우면 경고가 무뎌진다."""
    numbered = {"N1": {"title": SHARED, "symbols": ["005930", "000660"]}}
    assert _shared_evidence_conflicts(
        [_stock("000660", 0.05, ["N1"]), _stock("005930", -0.03, ["N1"])],
        numbered) == []


def test_없는_번호를_인용하면_충돌_판정에서_제외된다():
    """출처 게이트가 따로 잡는다 — 여기서 환각 번호를 근거로 세면 안 된다."""
    assert _shared_evidence_conflicts(
        [_stock("000660", 0.6, ["N9"]), _stock("005930", -0.5, ["N9"])], {}) == []


# ── 배치 수집 배선 ────────────────────────────────────
def test_배치_수집이_종목_간_중복을_걸러_반환한다(monkeypatch):
    """search_stock_news_batch 전체 경로 — 검색 결과에 공유 기사가 섞인 상황."""
    pools = {
        "삼성전자": [_item(SHARED), _item("삼성전자 A"), _item("삼성전자 B"),
                  _item("삼성전자 C")],
        "SK하이닉스": [_item(SHARED), _item("하이닉스 A"), _item("하이닉스 B"),
                    _item("하이닉스 C")],
    }
    monkeypatch.setattr(
        news, "_fetch_ranked",
        lambda query, days, oversample, name="": (pools[name], {"error": None}))

    out = news.search_stock_news_batch(
        {"005930": "삼성전자", "000660": "SK하이닉스"}, pause=0)

    assert [i["title"] for i in out["005930"]] == ["삼성전자 A", "삼성전자 B", "삼성전자 C"]
    assert [i["title"] for i in out["000660"]] == ["하이닉스 A", "하이닉스 B", "하이닉스 C"]


def test_수집_실패는_빈_목록이_아니라_원인으로_남는다(monkeypatch):
    """실패가 '뉴스 없는 날'로 위장되면 무인 운영에서 며칠간 모른다. (원칙 3)"""
    monkeypatch.setattr(
        news, "_fetch_ranked",
        lambda query, days, oversample, name="": ([], {"error": "HTTP 429: 한도 초과"}))

    errors: dict = {}
    out = news.search_stock_news_batch({"005930": "삼성전자"}, pause=0, errors=errors)

    assert out["005930"] == []
    assert "429" in errors["005930"]


def test_종목명이_없으면_이유를_남긴다():
    errors: dict = {}
    out = news.search_stock_news_batch({"005930": ""}, pause=0, errors=errors)
    assert out["005930"] == []
    assert errors["005930"]
