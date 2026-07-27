"""가상 체결의 사후 성과 계산 — dry_run 평가 루프의 핵심 데이터.

각 decision_log의 virtual_fills에 대해, 판단일 이후 1/5/20 거래일 종가 대비
가상 손익률을 계산해 outcomes 컬럼에 기록한다.
실행: python -m scripts.backfill_outcomes   (매일 1회 또는 주간 복기 전)
"""
import time
from datetime import timedelta

from db.database import SessionLocal
from db.models import DecisionLog

HORIZONS = [1, 5, 20]          # 거래일 기준


def _pnl(entry: float, close: float, side: str) -> float:
    raw = (close - entry) / entry * 100
    return round(raw if side == "BUY" else -raw, 2)


def backfill():
    from brokers.candles import get_daily_candles
    candle_cache: dict[str, list] = {}

    with SessionLocal() as s:
        rows = (s.query(DecisionLog)
                 .filter(DecisionLog.virtual_fills != [])
                 .order_by(DecisionLog.id).all())
        updated = 0
        for d in rows:
            decision_date = d.created_at.date().isoformat()
            outcomes = []
            for f in d.virtual_fills:
                sym = f["symbol"]
                if sym not in candle_cache:
                    try:
                        candle_cache[sym] = get_daily_candles(sym, 60)
                        time.sleep(0.4)          # rate limit 완충
                    except Exception:
                        candle_cache[sym] = []
                # 판단일 이후 거래일 종가들
                later = [c for c in candle_cache[sym] if c["time"] > decision_date]
                entry = f["virtual_price"]
                rec = {"symbol": sym, "side": f["side"], "virtual_price": entry}
                for h in HORIZONS:
                    rec[f"pnl_{h}d"] = (_pnl(entry, later[h - 1]["close"], f["side"])
                                        if len(later) >= h else None)
                outcomes.append(rec)
            if outcomes != (d.outcomes or []):
                d.outcomes = outcomes
                updated += 1
        s.commit()
    print(f"✅ backfill 완료: {len(rows)}건 검사, {updated}건 갱신")


if __name__ == "__main__":
    backfill()
