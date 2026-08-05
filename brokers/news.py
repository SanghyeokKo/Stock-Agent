"""뉴스 수집 — NAVER API HUB 뉴스 검색 API (국내 주식 뉴스).

왜 네이버인가:
- Tavily는 해외 웹 검색 기반이라 국내 종목 뉴스가 적고 노이즈(리뷰/채용/스포츠)가 섞인다
- 네이버 뉴스 검색은 공식 API로 국내 언론사 기사를 직접 인덱싱한다
- 크롤링이 아니므로 차단 위험이 없다 — 자동매매 운영 중 뉴스가 끊기면 판단이 오염된다

엔드포인트: GET https://naverapihub.apigw.ntruss.com/search/v1/news
인증: X-NCP-APIGW-API-KEY-ID / X-NCP-APIGW-API-KEY (네이버 클라우드 플랫폼 발급)

설계 원칙:
- 내부 _fetch()는 (items, meta)를 반환해 실패 원인을 남긴다.
  운영 경로(search_news)는 예외 없이 빈 배열을 주되, 진단 경로는 meta로 원인을 본다.
  '조용한 실패'는 자동매매에서 가장 위험하다.
- 종목 고유 기사를 시황 기사보다 앞세운다(_relevance_rank). 단 배제하지는 않는다 —
  급락장처럼 시장이 개별 종목을 지배하는 날이 있으므로 시황도 1건까지 남긴다.

반환 형태는 기존 Tavily 수집과 동일한 [{title, url, content}] 이므로
analysis.py의 출처 검증 게이트 등 나머지 로직은 수정할 필요가 없다.
"""
import html
import os
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import requests

ENDPOINT = "https://naverapihub.apigw.ntruss.com/search/v1/news"
ID_HEADER = "X-NCP-APIGW-API-KEY-ID"
SECRET_HEADER = "X-NCP-APIGW-API-KEY"

KST = timezone(timedelta(hours=9))
_TAG_RE = re.compile(r"<[^>]+>")

# 금융 전문 매체 — 하드 필터가 아니라 '우선 정렬'용.
# 하드 필터로 쓰면 단독 특종을 놓칠 수 있어, 순서만 앞당긴다.
PREFERRED_DOMAINS = (
    "hankyung.com", "mk.co.kr", "sedaily.com", "mt.co.kr", "edaily.co.kr",
    "fnnews.com", "yna.co.kr", "infostock.co.kr", "thebell.co.kr",
    "biz.chosun.com", "moneys.co.kr", "asiae.co.kr", "newsis.com",
)

# 종목명만으로 검색하면 채용·신제품·스포츠 기사가 섞이므로 금융 키워드로 한정한다.
QUERY_SUFFIX = "주가"

# 시황(시장 전체) 기사 판정 키워드.
# "마감"·"초반"은 단독으로 쓰면 오탐이 나므로 "장 마감"처럼 붙여서만 인정한다.
MARKET_KEYWORDS = (
    "코스피", "코스닥", "증시", "지수", "장 초반", "장 마감", "장 중반",
    "개장", "폐장", "사이드카", "서킷브레이커", "뉴욕증시", "나스닥", "다우지수",
    "외국인 순매수", "외국인 순매도", "기관 순매수", "기관 순매도",
)

# 종목 기사가 부족해도 시황으로 채우지 않는다 —
# 노이즈 3건보다 종목 기사 1건이 낫고, 뉴스가 적으면 LLM이 스스로 확신도를 낮춘다.
MAX_MARKET_WIDE = 1

# 종목 검색은 후처리 랭킹이 고를 후보 풀을 넓게 잡는다(최신순 상위를 시황이 독식하므로).
STOCK_OVERSAMPLE = 40

_NORM_RE = re.compile(r"[^0-9a-z가-힣]")


def _clean(text: str) -> str:
    """HTML 태그/엔티티 제거 — 네이버는 검색어를 <b>태그</b>로 감싸 반환한다."""
    return html.unescape(_TAG_RE.sub("", text or "")).strip()


def _parse_date(pub_date: str):
    """RFC822 → aware datetime. 실패 시 None."""
    try:
        dt = parsedate_to_datetime(pub_date)
        return dt.replace(tzinfo=KST) if dt.tzinfo is None else dt
    except Exception:
        return None


def _is_recent(pub_date: str, days: int) -> bool:
    """최근 days일 이내인가. 파싱 실패 시 True (섣불리 버리지 않음)."""
    dt = _parse_date(pub_date)
    if dt is None:
        return True
    return (datetime.now(timezone.utc) - dt) <= timedelta(days=days)


def _domain(url: str) -> str:
    try:
        return (urlparse(url).netloc or "").lower().replace("www.", "")
    except Exception:
        return ""


def _preference_rank(url: str) -> int:
    """금융 매체면 0, 아니면 1 — 정렬 키로 사용."""
    d = _domain(url)
    return 0 if any(p in d for p in PREFERRED_DOMAINS) else 1


def _norm(text: str) -> str:
    """공백·기호 제거 + 소문자 — 'SK 하이닉스'와 'SK하이닉스'를 같게 본다."""
    return _NORM_RE.sub("", (text or "").lower())


def _has_name(text: str, name: str) -> bool:
    """정규화 후 종목명 전체가 포함되는가.

    '전자'·'금융' 같은 접미어를 떼는 별칭 추정은 하지 않는다 — 오탐이 크고,
    이 판정은 하드 필터가 아니라 정렬 키라 놓쳐도 순서만 밀린다.
    """
    n = _norm(name)
    return bool(n) and n in _norm(text)


def _is_market_wide(title: str, content: str, name: str) -> bool:
    """시황 기사인가 = 시황 키워드가 있고, 제목이 이 종목 얘기가 아님.

    '삼성전자, 코스피 상승 견인'처럼 제목에 종목명이 있으면 시황이 아니다.
    """
    if not name:
        return False
    if _has_name(title, name):
        return False
    blob = _norm(f"{title} {content}")
    return any(_norm(k) in blob for k in MARKET_KEYWORDS)


def _relevance_rank(item: dict, name: str) -> int:
    """종목 관련성 순위 (작을수록 우선).

    0 제목에 종목명 / 1 본문에만 종목명 / 2 본문에만 + 시황 / 3 종목명 없음
    name이 없으면(범용 검색) 전부 0 — 기존 동작을 바꾸지 않는다.
    """
    if not name:
        return 0
    if item["name_in_title"]:
        return 0
    if _has_name(item.get("content", ""), name):
        return 2 if item["is_market_wide"] else 1
    return 3


def _select(items: list[dict], display: int, max_market_wide: int) -> tuple[list[dict], int]:
    """관련성 순으로 정렬된 목록에서 display개를 고른다. 시황은 상한까지만.

    반환: (선택된 목록, 시황 상한으로 버린 개수)
    """
    out: list[dict] = []
    used = dropped = 0
    for it in items:
        if len(out) >= display:
            break
        if it["is_market_wide"]:
            if used >= max_market_wide:
                dropped += 1
                continue
            used += 1
        out.append(it)
    return out, dropped


def _fetch(query: str, display: int, days: int, oversample: int,
           name: str = "") -> tuple[list[dict], dict]:
    """실제 호출 + 정제. 반환: (items, meta).

    name을 주면 종목 관련성 랭킹과 시황 상한이 적용된다(종목 뉴스 경로).
    meta에는 실패 원인과 단계별 개수를 담는다 — 왜 0건인지 추적하기 위함.
    """
    meta: dict = {
        "endpoint": ENDPOINT,
        "query": query, "days": days, "name": name,
        "client_id_set": bool(os.getenv("NAVER_CLIENT_ID")),
        "client_secret_set": bool(os.getenv("NAVER_CLIENT_SECRET")),
        "http_status": None, "error": None,
        "total_from_api": 0, "after_recency": 0, "after_dedupe": 0,
        # 왜 3건이 1건이 되었는지 보이게 한다 (조용한 실패 금지)
        "name_in_title": 0, "market_wide_seen": 0, "market_wide_dropped": 0,
        "server_time_kst": datetime.now(KST).isoformat(),
    }

    cid = os.getenv("NAVER_CLIENT_ID", "").strip()
    csec = os.getenv("NAVER_CLIENT_SECRET", "").strip()
    if not cid or not csec:
        meta["error"] = "NAVER_CLIENT_ID/SECRET 미설정 (.env 확인 후 서버 재시작)"
        return [], meta

    try:
        resp = requests.get(
            ENDPOINT,
            headers={ID_HEADER: cid, SECRET_HEADER: csec},
            params={"query": query, "display": min(oversample, 100),
                    "start": 1, "sort": "date", "format": "json"},  # date=최신순
            timeout=8,
        )
        meta["http_status"] = resp.status_code
        if resp.status_code != 200:
            # 401=키 오류, 403=Application에 뉴스 API 미선택, 429=한도 초과
            meta["error"] = f"HTTP {resp.status_code}: {resp.text[:300]}"
            return [], meta
        items = resp.json().get("items") or []
    except Exception as e:
        meta["error"] = f"{type(e).__name__}: {e}"
        return [], meta

    meta["total_from_api"] = len(items)

    recent = [it for it in items if _is_recent(it.get("pubDate", ""), days)]
    meta["after_recency"] = len(recent)
    if items and not recent:
        # 날짜 필터가 전부 걸러낸 경우 — 가장 최신 기사 날짜를 남겨 원인 파악을 돕는다
        meta["newest_pubdate_seen"] = items[0].get("pubDate")

    seen: set[str] = set()
    cleaned: list[dict] = []
    for it in recent:
        title = _clean(it.get("title", ""))
        if not title:
            continue
        key = re.sub(r"\W+", "", title)[:40]      # 제목 앞부분으로 중복 판정
        if key in seen:
            continue
        seen.add(key)
        content = _clean(it.get("description", ""))[:300]
        cleaned.append({
            "title": title,
            "url": it.get("originallink") or it.get("link") or "",
            "content": content,
            "published_at": it.get("pubDate", ""),
            "name_in_title": _has_name(title, name) if name else False,
            "is_market_wide": _is_market_wide(title, content, name),
        })
    meta["after_dedupe"] = len(cleaned)
    meta["name_in_title"] = sum(1 for c in cleaned if c["name_in_title"])
    meta["market_wide_seen"] = sum(1 for c in cleaned if c["is_market_wide"])

    # 종목 관련성 우선, 동순위는 금융 매체 우선.
    # 파이썬은 안정 정렬이라 동순위 안에서는 API가 준 최신순이 유지된다.
    cleaned.sort(key=lambda x: (_relevance_rank(x, name), _preference_rank(x["url"])))
    selected, dropped = _select(cleaned, display, MAX_MARKET_WIDE)
    meta["market_wide_dropped"] = dropped
    return selected, meta


def search_news(query: str, display: int = 3, days: int = 7,
                oversample: int = 20, name: str = "") -> list[dict]:
    """뉴스 검색 → [{title, url, content, published_at, name_in_title, is_market_wide}].

    oversample 개를 받아 (최신성 → 중복 제거 → 관련성·매체 정렬 → 시황 상한)
    정제 후 display 개 반환. 검색 상단에 시황·중복 기사가 끼는 경우가 많아
    사후 정제가 필요하다. name을 주면 종목 관련성 랭킹이 적용된다.
    """
    items, _ = _fetch(query, display, days, oversample, name)
    return items


def search_news_with_meta(query: str, display: int = 3, days: int = 7,
                          oversample: int = 20, name: str = "") -> tuple[list[dict], dict]:
    """진단용 — 결과와 함께 실패 원인/단계별 개수를 반환."""
    return _fetch(query, display, days, oversample, name)


def search_stock_news(name: str, display: int = 3, days: int = 7) -> list[dict]:
    """종목명으로 금융 뉴스 검색 — 종목명 단독 검색의 노이즈를 줄인다.

    네이버가 '삼성전자 주가'를 느슨하게 매칭해 시황 기사를 최신순 상위에 쏟아내므로,
    후보를 넓게 받아(STOCK_OVERSAMPLE) 종목 고유 기사를 앞세운 뒤 자른다.
    """
    if not name:
        return []
    return search_news(f"{name} {QUERY_SUFFIX}", display=display, days=days,
                       oversample=STOCK_OVERSAMPLE, name=name)


def search_stock_news_batch(names_by_symbol: dict[str, str], display: int = 3,
                            days: int = 7, pause: float = 0.1) -> dict[str, list[dict]]:
    """여러 종목의 뉴스를 순차 수집. {symbol: [뉴스…]}."""
    out: dict[str, list[dict]] = {}
    for i, (sym, name) in enumerate(names_by_symbol.items()):
        try:
            out[sym] = search_stock_news(name, display=display, days=days)
        except Exception:
            out[sym] = []
        if pause and i < len(names_by_symbol) - 1:
            time.sleep(pause)
    return out
