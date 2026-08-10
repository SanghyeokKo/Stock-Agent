"""뉴스 관련성 랭킹 — 시황 기사가 종목 기사를 밀어내지 않는지 검증.

네트워크 없이 순수 함수만 테스트한다 (_fetch의 정렬·선택 단계).
회귀 대상: 시황 기사가 여러 종목에 중복 인용돼 LLM 감성을 오염시킨 문제(7회 반복).
"""
import brokers.news as news
from brokers.news import (
    MAX_MARKET_WIDE, _has_name, _is_market_wide, _relevance_rank, _select,
)


def _item(title, content="", url="https://hankyung.com/x", name="삼성전자"):
    """_fetch가 만드는 형태와 동일한 아이템을 조립한다."""
    return {
        "title": title, "content": content, "url": url, "published_at": "",
        "name_in_title": _has_name(title, name),
        "is_market_wide": _is_market_wide(title, content, name),
        "dedupe_key": news._title_key(title), "shared_with": [],
    }


def _rank_and_select(items, name="삼성전자", display=3):
    ordered = sorted(items, key=lambda x: _relevance_rank(x, name))
    return _select(ordered, display, MAX_MARKET_WIDE)


# ── 종목명 매칭 ──────────────────────────────────────
def test_공백_기호가_달라도_종목명을_인식한다():
    assert _has_name("SK 하이닉스, 3분기 최대 실적", "SK하이닉스")
    assert _has_name("[특징주] KB금융 강세", "KB금융")
    assert not _has_name("코스피 6300선 회복", "삼성전자")


# ── 시황 판정 ────────────────────────────────────────
def test_제목에_종목명이_있으면_시황이_아니다():
    # '삼성전자, 코스피 상승 견인'은 코스피가 들어가도 종목 기사다
    assert not _is_market_wide("삼성전자, 코스피 상승 견인", "", "삼성전자")


def test_종목명_없이_시황_키워드만_있으면_시황이다():
    assert _is_market_wide("코스피 6300선 회복", "장 초반 상승세", "삼성전자")


def test_시황_키워드가_없으면_시황이_아니다():
    assert not _is_market_wide("반도체 업황 회복 조짐", "", "삼성전자")


# ── 정렬·선택 ────────────────────────────────────────
def test_제목에_종목명이_있는_기사가_우선한다():
    items = [
        _item("코스피 6300선 회복", "장 초반 상승"),
        _item("삼성전자, 3분기 영업이익 서프라이즈"),
    ]
    selected, _ = _rank_and_select(items)
    assert selected[0]["title"].startswith("삼성전자")


def test_시황_기사는_상한까지만_채택된다():
    items = [
        _item("코스피 6300선 회복", "장 초반 상승"),
        _item("증시 마감: 기관 순매도", "코스닥도 하락"),
        _item("나스닥 급락에 국내 증시 출렁", ""),
        _item("삼성전자, HBM 공급 확대"),
    ]
    selected, dropped = _rank_and_select(items, display=3)
    assert sum(1 for s in selected if s["is_market_wide"]) == MAX_MARKET_WIDE
    assert dropped >= 1


def test_종목_기사가_부족해도_시황으로_채우지_않는다():
    """노이즈 3건보다 1건이 낫다 — 뉴스가 적으면 LLM이 스스로 확신도를 낮춘다."""
    items = [
        _item("코스피 6300선 회복", "장 초반 상승"),
        _item("증시 마감: 기관 순매도", ""),
    ]
    selected, _ = _rank_and_select(items, display=3)
    assert len(selected) == MAX_MARKET_WIDE


def test_종목_기사가_없으면_시황이라도_1건은_남는다():
    """급락장처럼 시장이 종목을 지배하는 날이 있어 완전 배제하지 않는다."""
    items = [_item("코스피 급락, 사이드카 발동", "")]
    selected, _ = _rank_and_select(items, display=3)
    assert len(selected) == 1


def test_본문에만_종목명이_있는_기사는_제목_매칭보다_뒤다():
    items = [
        _item("반도체주 동반 상승", "삼성전자와 SK하이닉스가 상승했다"),
        _item("삼성전자, 신규 파운드리 수주"),
    ]
    selected, _ = _rank_and_select(items)
    assert selected[0]["name_in_title"]
    assert not selected[1]["name_in_title"]


class _FakeResp:
    status_code = 200

    def __init__(self, items):
        self._items = items

    def json(self):
        return {"items": self._items}


def test_fetch_전체_경로가_종목_기사를_앞세우고_meta에_이유를_남긴다(monkeypatch):
    """운영 경로(_fetch) 통합 — 정렬 키·시황 상한·진단 카운터가 함께 동작하는지."""
    monkeypatch.setenv("NAVER_CLIENT_ID", "id")
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "secret")
    api_items = [
        # 최신순으로 시황이 상단을 독식한 상황을 재현한다
        {"title": "코스피 6300선 회복", "description": "장 초반 상승",
         "originallink": "https://yna.co.kr/1", "pubDate": ""},
        {"title": "증시 마감: 기관 순매도", "description": "코스닥도 하락",
         "originallink": "https://mk.co.kr/2", "pubDate": ""},
        # 네이버는 검색어를 <b> 태그로 감싸 반환한다 — _clean이 제거해야 한다
        {"title": "<b>삼성전자</b>, HBM 공급 확대", "description": "수주 확대",
         "originallink": "https://blog.example.com/3", "pubDate": ""},
    ]
    monkeypatch.setattr(news.requests, "get",
                        lambda *_a, **_k: _FakeResp(api_items))

    items, meta = news._fetch("삼성전자 주가", display=3, days=7,
                              oversample=40, name="삼성전자")

    assert meta["error"] is None
    # 비선호 매체(blog)라도 종목 고유 기사가 시황보다 앞선다
    assert items[0]["title"] == "삼성전자, HBM 공급 확대"
    assert sum(1 for i in items if i["is_market_wide"]) == MAX_MARKET_WIDE
    assert meta["name_in_title"] == 1
    assert meta["market_wide_seen"] == 2
    assert meta["market_wide_dropped"] == 1


def test_종목명이_없으면_기존_동작을_유지한다():
    """범용 search_news 경로 — 관련성 랭킹도 시황 상한도 적용되지 않는다."""
    items = [_item("코스피 6300선 회복", "", name=""),
             _item("증시 마감", "", name="")]
    selected, dropped = _rank_and_select(items, name="", display=3)
    assert len(selected) == 2
    assert dropped == 0
