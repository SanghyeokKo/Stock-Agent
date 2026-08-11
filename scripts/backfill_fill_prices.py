"""과거 체결 로그의 filled_price 백필 — 체결 관리 도입 전 주문 보정.

체결가가 없는 주문에 대해 연결된 제안(proposal)의 주문가(limit_price)를
잠정 체결가로 채운다. 지정가 주문은 주문가 근처에서 체결되므로 근사값으로 유효.
실행: python -m scripts.backfill_fill_prices

★ 이 스크립트는 상태(status)를 바꾸지 않는다.
  예전 버전은 submitted → filled 로 뒤집었는데, 브로커에 물어보지도 않고
  '체결완료'를 만들어내는 바람에 체결 폴링이 고장난 사실이 가려졌다.
  (2026-08 진단: 폴링은 한 번도 동작한 적 없었고, UI의 '체결완료'는
   전부 이 스크립트가 찍은 값이었다)
  상태 확정은 execution/fill_manager.reconcile_fills 만 한다.
"""
from db.database import SessionLocal
from db.models import OrderProposal, TradeLog


def backfill():
    # 이미 체결이 확정된 주문만 대상. submitted/unconfirmed는 손대지 않는다.
    filled_statuses = ("filled", "partial", "simulated")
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
                updated += 1
        s.commit()
    print(f"✅ filled_price 백필: {len(rows)}건 검사, {updated}건 보정")
    print("   (연결된 제안이 없는 주문은 주문가를 알 수 없어 건너뜀)")
    print("   ※ 주문가 기반 근사값이다. 실제 체결가는 reconcile_fills가 덮어쓴다.")


if __name__ == "__main__":
    backfill()
