"""과거 체결 로그의 filled_price 백필 — 체결 관리 도입 전 주문 보정.

체결가가 없는 주문에 대해 연결된 제안(proposal)의 주문가(limit_price)를
잠정 체결가로 채운다. 지정가 주문은 주문가 근처에서 체결되므로 근사값으로 유효.
실행: python -m scripts.backfill_fill_prices
"""
from db.database import SessionLocal
from db.models import OrderProposal, TradeLog


def backfill():
    filled_statuses = ("filled", "partial", "simulated", "submitted")
    with SessionLocal() as s:
        rows = (s.query(TradeLog)
                 .filter(TradeLog.filled_price.is_(None))
                 .filter(TradeLog.status.in_(filled_statuses))
                 .all())
        updated = 0
        for t in rows:
            price = None
            if t.proposal_id:
                p = s.get(OrderProposal, t.proposal_id)
                if p:
                    price = float(p.limit_price)
            if price:
                t.filled_price = price
                if not t.filled_qty:
                    t.filled_qty = t.qty
                # submitted였지만 실제로는 체결된 과거 주문 → filled로 표시
                if t.status == "submitted":
                    t.status = "filled"
                updated += 1
        s.commit()
    print(f"✅ filled_price 백필: {len(rows)}건 검사, {updated}건 보정")
    print("   (연결된 제안이 없는 주문은 주문가를 알 수 없어 건너뜀)")


if __name__ == "__main__":
    backfill()
