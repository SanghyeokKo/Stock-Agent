"""보유 포지션의 매수 후 고점 추적 — 트레일링 스톱의 기반 데이터.

트레일링 스톱: '고점 대비 N% 하락하면 매도'. 이를 위해 각 보유 종목의
매수 이후 최고가를 지속 기록해야 한다. 사이클마다 현재가로 고점을 갱신한다.
"""
from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from db.database import Base


class PositionPeak(Base):
    __tablename__ = "position_peaks"
    symbol: Mapped[str] = mapped_column(String(20), primary_key=True)
    peak_price: Mapped[float] = mapped_column(Numeric(12, 2))   # 매수 후 최고가
    avg_price: Mapped[float] = mapped_column(Numeric(12, 2))    # 기준 평단 (평단 바뀌면 리셋)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc))


def update_peaks(holdings: list[dict], quotes: dict[str, dict]) -> dict[str, float]:
    """보유 종목의 고점을 현재가로 갱신하고, {symbol: 고점대비 하락률%} 반환.

    - 신규 보유: 고점 = 현재가로 초기화
    - 평단이 바뀜(추가 매수/일부 매도): 고점을 현재가로 리셋 (새 기준)
    - 미보유가 된 종목: 레코드 삭제
    반환값(drawdown_from_peak)은 signals에 병합되어 트레일링 스톱 규칙이 사용.
    """
    from db.database import SessionLocal

    held = {h["symbol"]: h for h in holdings}
    result: dict[str, float] = {}

    with SessionLocal() as s:
        existing = {p.symbol: p for p in s.query(PositionPeak).all()}

        # 미보유가 된 종목 정리
        for sym in list(existing):
            if sym not in held:
                s.delete(existing[sym])

        for sym, h in held.items():
            cur = (quotes.get(sym) or {}).get("price") or h.get("current_price")
            if cur is None:
                continue
            avg = h.get("avg_price")
            row = existing.get(sym)

            if row is None:
                row = PositionPeak(symbol=sym, peak_price=cur, avg_price=avg or cur)
                s.add(row)
            elif avg and abs(float(row.avg_price) - avg) > 0.01:
                # 평단 변경 → 새 포지션으로 간주, 고점 리셋
                row.peak_price, row.avg_price = cur, avg
            elif cur > float(row.peak_price):
                row.peak_price = cur                    # 신고가 갱신

            peak = float(row.peak_price)
            result[sym] = round((cur - peak) / peak * 100, 2) if peak else 0.0

        s.commit()
    return result
