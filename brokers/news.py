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


def _fetch(query: str, display: int, days: int, oversample: int) -> tuple[list[dict], dict]:
    """실제 호출 + 정제. 반환: (items, meta).

    meta에는 실패 원인과 단계별 개수를 담는다 — 왜 0건인지 추적하기 위함.
    """
    meta: dict = {
        "endpoint": ENDPOINT,
        "query": query, "days": days,
        "client_id_set": bool(os.getenv("NAVER_CLIENT_ID")),
        "client_secret_set": bool(os.getenv("NAVER_CLIENT_SECRET")),
        "http_status": None, "error": None,
        "total_from_api": 0, "after_recency": 0, "after_dedupe": 0,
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
        cleaned.append({
            "title": title,
            "url": it.get("originallink") or it.get("link") or "",
            "content": _clean(it.get("description", ""))[:300],
            "published_at": it.get("pubDate", ""),
        })
    meta["after_dedupe"] = len(cleaned)

    cleaned.sort(key=lambda x: _preference_rank(x["url"]))   # 금융 매체 우선
    return cleaned[:display], meta


def search_news(query: str, display: int = 3, days: int = 7,
                oversample: int = 20) -> list[dict]:
    """뉴스 검색 → [{title, url, content, published_at}].

    oversample 개를 받아 (최신성 → 중복 제거 → 금융매체 우선) 정제 후 display 개 반환.
    검색 상단에 광고성/중복 기사가 끼는 경우가 많아 사후 정제가 필요하다.
    """
    items, _ = _fetch(query, display, days, oversample)
    return items


def search_news_with_meta(query: str, display: int = 3, days: int = 7,
                          oversample: int = 20) -> tuple[list[dict], dict]:
    """진단용 — 결과와 함께 실패 원인/단계별 개수를 반환."""
    return _fetch(query, display, days, oversample)


def search_stock_news(name: str, display: int = 3, days: int = 7) -> list[dict]:
    """종목명으로 금융 뉴스 검색 — 종목명 단독 검색의 노이즈를 줄인다."""
    if not name:
        return []
    return search_news(f"{name} {QUERY_SUFFIX}", display=display, days=days)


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
