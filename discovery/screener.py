"""스크리닝 엔진 — 종목 유니버스에서 정량 기준으로 후보를 압축한다.

원칙 유지: 모든 수치 계산·필터링은 순수 코드. LLM은 이 결과를 '읽기만' 한다.
Stage D 1단계: 수천 종목 → 정량 필터 → 상위 N개 후보 (LLM 비용/환각 통제)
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


def _universe(criteria: ScreenCriteria, limit: int = 40) -> list[tuple[str, str]]:
    """유니버스 후보 — 토스 거래대금 랭킹 우선, 실패 시 종목 마스터.

    거래대금 상위는 '오늘 시장이 주목하는 종목'이라 발굴 후보로 유용하다.
    랭킹을 못 쓰면(토스 미연결 등) 기존처럼 마스터에서 추출한다.
    """
    # 1) 토스 거래대금 랭킹 시도
    try:
        from brokers.factory import get_quote_broker
        broker = get_quote_broker()
        if hasattr(broker, "get_ranking"):
            ranked = broker.get_ranking(
                ranking_type="MARKET_TRADING_AMOUNT",
                market="KR", duration="realtime", count=limit)
            if ranked:
                # 종목명은 마스터/토스에서 보강 (랭킹 응답엔 이름 없음)
                symbols = [r["symbol"] for r in ranked]
                names = _resolve_universe_names(symbols)
                return [(sym, names.get(sym, sym)) for sym in symbols]
    except Exception:
        pass

    # 2) 폴백: 종목 마스터
    with SessionLocal() as s:
        rows = (s.query(StockMaster)
                 .filter_by(market=criteria.market, is_tradable=True)
                 .order_by(StockMaster.symbol)
                 .limit(limit).all())
        return [(r.symbol, r.name) for r in rows]


def _resolve_universe_names(symbols: list[str]) -> dict[str, str]:
    """랭킹 종목의 이름을 마스터에서 조회 (없으면 코드)."""
    with SessionLocal() as s:
        rows = (s.query(StockMaster)
                 .filter(StockMaster.symbol.in_(symbols)).all())
        return {r.symbol: r.name for r in rows}


def screen(criteria: ScreenCriteria, held_symbols: set[str] | None = None,
           universe: list[tuple[str, str]] | None = None) -> list[Candidate]:
    """정량 필터를 통과한 후보 목록 반환 (LLM 이전 단계)."""
    import time

    try:
        from brokers.factory import get_quote_broker as gb
    except ImportError:
        from brokers.factory import get_broker as gb
    broker = gb()
    is_real = hasattr(broker, "_get")

    held = held_symbols or set()
    pool = universe or _universe(criteria)
    candidates: list[Candidate] = []

    for sym, name in pool:
        if criteria.exclude_held and sym in held:
            continue
        try:
            q = broker.get_domestic_quote(sym)
        except Exception:
            continue                       # 개별 실패는 건너뛴다 (전체는 살린다)
        finally:
            if is_real:
                time.sleep(0.35)           # rate limit 완충

        reasons = []
        if not (criteria.min_price <= q.price <= criteria.max_price):
            continue
        if q.change_rate > criteria.max_daily_change:
            continue                       # 급등 추격 금지 (기존 규칙과 일관)
        if q.change_rate < criteria.min_daily_change:
            continue
        reasons.append(f"가격대 적정({q.price:,.0f}원)")
        reasons.append(f"당일 등락 {q.change_rate:+.2f}% (필터 통과)")

        # ── Step A: 밸류에이션 필터 ──
        from brokers.fundamentals import get_fundamentals
        f = get_fundamentals(sym)
        if is_real:
            time.sleep(0.35)
        per, pbr = f.get("per"), f.get("pbr")

        if criteria.require_fundamentals and per is None:
            continue                       # 지표를 못 구한 종목은 판단 근거 부족 → 제외
        if criteria.max_per is not None and per is not None and per > criteria.max_per:
            continue
        if criteria.min_per is not None and per is not None and per < criteria.min_per:
            continue
        if criteria.max_pbr is not None and pbr is not None and pbr > criteria.max_pbr:
            continue
        if per is not None:
            reasons.append(f"PER {per}")
        if pbr is not None:
            reasons.append(f"PBR {pbr}")

        candidates.append(Candidate(
            symbol=sym, name=q.name or name, price=q.price,
            change_rate=q.change_rate,
            metrics={"price": q.price, "daily_change_pct": q.change_rate,
                     "per": per, "pbr": pbr, "roe": f.get("roe")},
            screen_reasons=reasons,
        ))
        if len(candidates) >= criteria.max_candidates:
            break

    return candidates
