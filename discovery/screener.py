"""스크리닝 엔진 — 종목 유니버스에서 정량 기준으로 후보를 압축한다.

원칙 유지: 모든 수치 계산·필터링은 순수 코드. LLM은 이 결과를 '읽기만' 한다.
Stage D 1단계: 수천 종목 → 정량 필터 → 상위 N개 후보 (LLM 비용/환각 통제)

관찰 가능성: screen()은 (후보, ScreenReport)를 돌려준다.
'0건'에는 원인이 여럿이다 — 유니버스를 못 받았거나, 시세가 전멸했거나,
필터가 다 걸렀거나. 이걸 구분하지 못하면 '오늘은 후보가 없네'로 넘어가고
유니버스가 망가진 채 몇 주가 지난다. (원칙 3)
"""
from dataclasses import dataclass, field

from db.database import SessionLocal
from db.models import StockMaster


@dataclass
class ScreenCriteria:
    """스크리닝 기준 — 전략 명세서에서 오는 값 (코드 하드코딩 금지)."""
    market: str = "KOSPI"
    max_candidates: int = 8          # LLM에 넘길 최종 후보 수 (비용 통제)
    min_price: int = 3_000           # 동전주 배제
    max_price: int = 2_000_000       # 1회 주문 상한 대비 현실적 가격
    max_daily_change: float = 5.0    # 급등 종목 배제(추격 금지 원칙)
    min_daily_change: float = -10.0  # 급락 종목 배제(하락 추세 회피)
    exclude_held: bool = False       # 이미 보유한 종목 제외 여부
    # ── Step A: 밸류에이션 필터 (None이면 해당 필터 미적용) ──
    max_per: float | None = 30.0     # 고평가 배제
    min_per: float | None = 3.0      # 이상치(적자전환 등) 배제
    max_pbr: float | None = 5.0
    require_fundamentals: bool = True  # 지표를 못 구한 종목은 후보에서 제외


@dataclass
class Candidate:
    symbol: str
    name: str
    price: float
    change_rate: float
    metrics: dict = field(default_factory=dict)
    screen_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"symbol": self.symbol, "name": self.name, "price": self.price,
                "change_rate": self.change_rate, "metrics": self.metrics,
                "screen_reasons": self.screen_reasons}


# 탈락 사유 라벨 — 화면·CLI에 그대로 노출되므로 사람이 읽는 문구로 둔다
DROP_HELD = "이미 보유(목표비중에 있음)"
DROP_QUOTE = "시세 조회 실패"
DROP_PRICE = "가격대 벗어남"
DROP_SURGE = "급등(상한 초과)"
DROP_PLUNGE = "급락(하한 미만)"
DROP_NO_FUND = "재무지표 없음(PER 조회 실패)"
DROP_PER_HIGH = "PER 상한 초과"
DROP_PER_LOW = "PER 하한 미만"
DROP_PBR_HIGH = "PBR 상한 초과"

# 유니버스를 마스터에서 뽑을 때의 정렬은 '종목코드 오름차순'이다.
# 거래대금 상위와는 전혀 다른 집합(소형주 위주)이므로 폴백은 반드시 드러내야 한다.
UNIVERSE_RANKING = "toss_ranking"
UNIVERSE_FALLBACK = "stock_master"


@dataclass
class ScreenReport:
    """스크리닝 단계별 통과/탈락 집계 — '0건'의 원인을 구분하기 위한 기록."""
    universe_source: str = UNIVERSE_FALLBACK
    universe_error: str | None = None      # 랭킹을 못 쓴 이유 (있으면 폴백된 것)
    universe_count: int = 0
    scanned: int = 0                       # 실제로 조회한 종목 수
    passed: int = 0
    quote_fallback: int = 0                # 시세를 KIS 폴백으로 받은 종목 수
    stopped_early: bool = False            # max_candidates 도달로 조기 종료했는가
    dropped: dict = field(default_factory=dict)        # {사유: 건수}
    samples: dict = field(default_factory=dict)        # {사유: [설명 …]} 최대 3건
    quote_errors: dict = field(default_factory=dict)   # {symbol: 오류} 최대 5건

    def drop(self, reason: str, detail: str = "") -> None:
        self.dropped[reason] = self.dropped.get(reason, 0) + 1
        if detail:
            s = self.samples.setdefault(reason, [])
            if len(s) < 3:
                s.append(detail)

    @property
    def universe_degraded(self) -> bool:
        """거래대금 랭킹을 못 써서 엉뚱한 유니버스를 본 상태인가."""
        return self.universe_source != UNIVERSE_RANKING

    def to_dict(self) -> dict:
        return {"universe_source": self.universe_source,
                "universe_error": self.universe_error,
                "universe_degraded": self.universe_degraded,
                "universe_count": self.universe_count, "scanned": self.scanned,
                "passed": self.passed, "quote_fallback": self.quote_fallback,
                "stopped_early": self.stopped_early,
                "dropped": self.dropped, "samples": self.samples,
                "quote_errors": self.quote_errors}


def _universe(criteria: ScreenCriteria, limit: int = 40,
              report: ScreenReport | None = None) -> list[tuple[str, str]]:
    """유니버스 후보 — 토스 거래대금 랭킹 우선, 실패 시 종목 마스터.

    거래대금 상위는 '오늘 시장이 주목하는 종목'이라 발굴 후보로 유용하다.
    랭킹을 못 쓰면(토스 403 등) 마스터에서 추출하는데, 이건 종목코드 오름차순
    40개라 거래대금 상위와 완전히 다른 집합이다(000020 동화약품…).
    폴백이 조용히 일어나면 '스크리닝 통과 후보 없음'만 보이고 유니버스가
    망가진 줄 모른다 — 그래서 report에 사유를 남긴다. (원칙 3)
    """
    rep = report if report is not None else ScreenReport()

    # 1) 토스 거래대금 랭킹 시도
    try:
        from brokers.factory import get_quote_broker
        broker = get_quote_broker()
        if not hasattr(broker, "get_ranking"):
            rep.universe_error = f"{type(broker).__name__}는 랭킹 미지원"
        else:
            ranked = broker.get_ranking(
                ranking_type="MARKET_TRADING_AMOUNT",
                market="KR", duration="realtime", count=limit)
            if ranked:
                # 종목명은 마스터/토스에서 보강 (랭킹 응답엔 이름 없음)
                symbols = [r["symbol"] for r in ranked]
                names = _resolve_universe_names(symbols)
                rep.universe_source = UNIVERSE_RANKING
                rep.universe_count = len(symbols)
                return [(sym, names.get(sym, sym)) for sym in symbols]
            rep.universe_error = "거래대금 랭킹이 빈 응답"
    except Exception as e:
        rep.universe_error = f"{type(e).__name__}: {e}"

    # 2) 폴백: 종목 마스터 (종목코드 오름차순 — 거래대금 상위가 아니다)
    with SessionLocal() as s:
        rows = (s.query(StockMaster)
                 .filter_by(market=criteria.market, is_tradable=True)
                 .order_by(StockMaster.symbol)
                 .limit(limit).all())
        rep.universe_source = UNIVERSE_FALLBACK
        rep.universe_count = len(rows)
        return [(r.symbol, r.name) for r in rows]


def _resolve_universe_names(symbols: list[str]) -> dict[str, str]:
    """랭킹 종목의 이름을 마스터에서 조회 (없으면 코드)."""
    with SessionLocal() as s:
        rows = (s.query(StockMaster)
                 .filter(StockMaster.symbol.in_(symbols)).all())
        return {r.symbol: r.name for r in rows}


def screen(criteria: ScreenCriteria, held_symbols: set[str] | None = None,
           universe: list[tuple[str, str]] | None = None,
           pause: float = 0.35) -> tuple[list[Candidate], ScreenReport]:
    """정량 필터를 통과한 후보와 단계별 집계를 반환 (LLM 이전 단계).

    report를 함께 돌려주는 이유: 후보 0건은 원인이 여럿인데(유니버스 이상,
    시세 전멸, 필터 과다) 목록만 보면 전부 똑같이 '0건'으로 보인다.

    시세는 get_quote_resilient로 받는다 — 예전에는 get_quote_broker()를 직접 써서
    토스가 403이면 전 종목이 '조회 실패'로 탈락했다. 매매 사이클은 quotes.py 폴백
    덕에 살아남는데 발굴만 죽어 '후보 없음'으로 보였다. (원칙 5)
    """
    import time

    from brokers.quotes import get_quote_resilient

    report = ScreenReport()
    quote_broker_dead = False   # 1순위가 죽은 게 확인되면 종목마다 재시도하지 않는다

    held = held_symbols or set()
    if universe is not None:
        pool = universe
        report.universe_source = "caller"
        report.universe_count = len(pool)
    else:
        pool = _universe(criteria, report=report)
    candidates: list[Candidate] = []

    for sym, name in pool:
        if criteria.exclude_held and sym in held:
            report.drop(DROP_HELD, sym)
            continue
        report.scanned += 1
        q = get_quote_resilient(sym, skip_quote_broker=quote_broker_dead)
        if pause:
            time.sleep(pause)              # rate limit 완충
        if q.get("source") != "quote_broker":
            # 1순위(토스)가 이 종목에서 실패했다 = 나머지도 실패한다.
            # 죽은 브로커에 종목 수만큼 재시도하면 발굴이 눈에 띄게 느려진다.
            quote_broker_dead = True
        price, change = q.get("price"), q.get("change_rate")
        if price is None or change is None:
            # 개별 실패는 건너뛴다(전체는 살린다). 단, 조용히 넘기지는 않는다 —
            # 전 종목이 여기서 죽으면 '후보 없음'이 아니라 '시세가 끊긴 것'이다.
            report.drop(DROP_QUOTE, sym)
            if len(report.quote_errors) < 5:
                report.quote_errors[sym] = q.get("error") or "unknown"
            continue
        if q.get("source") == "order_broker_fallback":
            report.quote_fallback += 1

        reasons = []
        if not (criteria.min_price <= price <= criteria.max_price):
            report.drop(DROP_PRICE, f"{name}({sym}) {price:,.0f}원")
            continue
        if change > criteria.max_daily_change:
            report.drop(DROP_SURGE, f"{name}({sym}) {change:+.2f}%")
            continue                       # 급등 추격 금지 (기존 규칙과 일관)
        if change < criteria.min_daily_change:
            report.drop(DROP_PLUNGE, f"{name}({sym}) {change:+.2f}%")
            continue
        reasons.append(f"가격대 적정({price:,.0f}원)")
        reasons.append(f"당일 등락 {change:+.2f}% (필터 통과)")

        # ── Step A: 밸류에이션 필터 ──
        from brokers.fundamentals import get_fundamentals
        f = get_fundamentals(sym)
        if pause:
            time.sleep(pause)
        per, pbr = f.get("per"), f.get("pbr")

        if criteria.require_fundamentals and per is None:
            # 지표를 못 구한 종목은 판단 근거 부족 → 제외.
            # 다만 이게 다수면 필터가 아니라 KIS 재무 TR이 죽은 것일 수 있다.
            report.drop(DROP_NO_FUND, f"{name}({sym})")
            continue
        if criteria.max_per is not None and per is not None and per > criteria.max_per:
            report.drop(DROP_PER_HIGH, f"{name}({sym}) PER {per}")
            continue
        if criteria.min_per is not None and per is not None and per < criteria.min_per:
            report.drop(DROP_PER_LOW, f"{name}({sym}) PER {per}")
            continue
        if criteria.max_pbr is not None and pbr is not None and pbr > criteria.max_pbr:
            report.drop(DROP_PBR_HIGH, f"{name}({sym}) PBR {pbr}")
            continue
        if per is not None:
            reasons.append(f"PER {per}")
        if pbr is not None:
            reasons.append(f"PBR {pbr}")

        # 종목명은 마스터 이름을 우선한다. KIS 시세는 name에 업종명(bstp_kor_isnm)을
        # 주므로 폴백 시 '동화약품'이 '제약'이 된다. 이 이름은 발굴 뉴스 검색어로
        # 그대로 쓰여('제약 주가') 근거가 통째로 엉뚱해진다.
        candidates.append(Candidate(
            symbol=sym, name=(name if name and name != sym else q.get("name") or sym),
            price=price,
            change_rate=change,
            metrics={"price": price, "daily_change_pct": change,
                     "per": per, "pbr": pbr, "roe": f.get("roe")},
            screen_reasons=reasons,
        ))
        if len(candidates) >= criteria.max_candidates:
            # 남은 유니버스는 보지 않았다 — '탈락'이 아니라 '미조회'로 구분해야
            # 탈락 집계를 잘못 읽지 않는다
            report.stopped_early = True
            break

    report.passed = len(candidates)
    return candidates, report
