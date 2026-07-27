"""Signal Engine — 모든 수치 계산을 담당하는 순수 함수 계층.

LLM은 산수를 하지 않는다. 여기서 계산된 결과만 규칙/LLM에 전달된다.
입력은 브로커 DTO를 dict로 변환한 표준 형태를 받아 브로커와 무관하다.
"""
from typing import Optional


def compute_signals(
    holdings: list[dict],          # [{symbol, name, quantity, avg_price, current_price}]
    quotes: dict[str, dict],       # {symbol: {price, change_rate}}
    targets: dict[str, float],     # {symbol: 목표비중%}  (현금은 미포함)
    cash: float,
    last_trade_days: Optional[dict[str, int]] = None,
    market_daily_change_pct: float = 0.0,
    fundamentals: Optional[dict[str, dict]] = None,   # {symbol: {per, pbr, roe, ...}}
    sector_pers: Optional[dict[str, float]] = None,   # {symbol: 업종평균PER}
    peak_drawdowns: Optional[dict[str, float]] = None,  # {symbol: 고점대비 하락률%}
) -> dict:
    """종목별/포트폴리오 시그널 계산. 반환: {"symbols": {...}, "portfolio": {...}}

    fundamentals가 주어지면 per/pbr/roe/per_vs_sector 지표가 채워진다.
    값이 없으면 None → 해당 지표를 쓰는 규칙은 발동하지 않는다 (보수적 기본값).
    """
    last_trade_days = last_trade_days or {}
    fundamentals = fundamentals or {}
    sector_pers = sector_pers or {}
    peak_drawdowns = peak_drawdowns or {}
    held = {h["symbol"]: h for h in holdings}

    stock_value = sum(h["quantity"] * h["current_price"] for h in holdings)
    total_asset = stock_value + cash

    symbols: dict[str, dict] = {}
    for sym in set(held) | set(targets):
        h = held.get(sym)
        cur_price = (quotes.get(sym) or {}).get("price") or (h["current_price"] if h else None)
        value = h["quantity"] * h["current_price"] if h else 0.0
        weight = (value / total_asset * 100) if total_asset > 0 else 0.0
        target = targets.get(sym, 0.0)
        f = fundamentals.get(sym) or {}
        per = f.get("per")
        sector_per = sector_pers.get(sym)
        symbols[sym] = {
            "current_price": cur_price,
            "quantity": h["quantity"] if h else 0,
            "weight_pct": round(weight, 2),
            "target_weight_pct": target,
            "drift_pct": round(weight - target, 2),      # +면 초과보유, -면 부족
            "drawdown_from_avg": (
                round((h["current_price"] - h["avg_price"]) / h["avg_price"] * 100, 2)
                if h and h["avg_price"] else None
            ),
            "daily_change_pct": (quotes.get(sym) or {}).get("change_rate"),
            "days_since_last_trade": last_trade_days.get(sym),
            # ── 재무지표 (Step A) — 없으면 None → 해당 규칙 미발동 ──
            "per": per,
            "pbr": f.get("pbr"),
            "roe": f.get("roe"),
            "per_vs_sector": (round(per / sector_per, 2)
                              if (per and sector_per) else None),
            # ── Step B: 트레일링 스톱용 고점 대비 하락률 ──
            "drawdown_from_peak": peak_drawdowns.get(sym),
        }

    portfolio = {
        "total_asset": round(total_asset, 2),
        "cash": round(cash, 2),
        "cash_pct": round(cash / total_asset * 100, 2) if total_asset > 0 else 100.0,
        "market_daily_change_pct": market_daily_change_pct,
    }
    return {"symbols": symbols, "portfolio": portfolio}


# ── KRX 호가단위 (이거 안 지키면 주문 API가 거부함) ──
_TICKS = [(2000, 1), (5000, 5), (20000, 10), (50000, 50),
          (200000, 100), (500000, 500), (float("inf"), 1000)]


def krx_tick_size(price: float) -> int:
    for limit, tick in _TICKS:
        if price < limit:
            return tick
    return 1000


def round_to_tick(price: float, side: str) -> int:
    """매수는 내림(불리하지 않게), 매도는 올림 후 호가단위 정렬."""
    tick = krx_tick_size(price)
    units = price / tick
    aligned = (int(units) if side == "BUY" else -int(-units // 1) * -1 if False else int(units + 0.999999)) * tick
    # 단순화: BUY=floor, SELL=ceil
    import math
    aligned = (math.floor(units) if side == "BUY" else math.ceil(units)) * tick
    return int(aligned)
