"""주문 상태 오분류 복구 — 'error'로 잘못 기록된 접수불명 주문을 되살린다.

배경 (2026-08 진단):
  주문 전송이 타임아웃되면 order_executor가 status='error'로 기록했다.
  하지만 타임아웃은 '거부'가 아니라 '모름'이다. 요청이 이미 거래소까지
  갔을 수 있고, 실제로 2026-08-04 005930 손절 매도 11주가 그렇게 체결됐는데
  장부에는 '오류'로 남아 실현손익에서 통째로 빠져 있었다.

이 스크립트는 브로커가 명시적으로 거부한 기록("KIS 주문 거부: …")만 error로
남기고, 접수 여부가 불명인 기록을 'unconfirmed'로 되돌린다.
되돌린 뒤 reconcile_fills가 브로커 합계와 대조해 실제 상태를 확정한다.

또한 체결 폴링이 고장나 있던 동안 backfill_fill_prices가 '주문가'를 체결가로
채워 넣은 기록이 남아 있다. 실제 체결가와 어긋나 실현손익이 틀어지므로
브로커 조회값으로 다시 맞춘다.

실행:
  python -m scripts.repair_order_status          # 미리보기 (DB 변경 없음)
  python -m scripts.repair_order_status --apply  # 실제 반영
"""
import sys

from db.database import SessionLocal
from db.models import TradeLog

# 브로커가 주문을 받고 명시적으로 거절했다는 증거
EXPLICIT_REJECTION = "KIS 주문 거부"


def _is_ambiguous(raw: dict) -> bool:
    """접수 여부가 불명인가 (= 거부 증거가 없는 실패인가)."""
    if not isinstance(raw, dict):
        return False
    if raw.get("ambiguous") is True:
        return True
    msg = str(raw.get("error") or "")
    if not msg:
        return False
    return EXPLICIT_REJECTION not in msg


def repair(apply: bool = False) -> list[dict]:
    changed = []
    with SessionLocal() as s:
        rows = (s.query(TradeLog).filter(TradeLog.status == "error")
                 .order_by(TradeLog.id).all())
        for t in rows:
            if not _is_ambiguous(t.raw_response):
                continue
            changed.append({"id": t.id, "symbol": t.symbol, "side": t.side,
                            "qty": t.qty, "created_at": str(t.created_at),
                            "error": str((t.raw_response or {}).get("error"))[:120]})
            if apply:
                t.status = "unconfirmed"
                raw = dict(t.raw_response or {})
                raw["ambiguous"] = True
                raw["sync_note"] = "접수 여부 불명으로 재분류 (repair_order_status)"
                t.raw_response = raw
        if apply:
            s.commit()
    return changed


def verify_prices(apply: bool = False, tolerance: float = 0.5) -> list[dict]:
    """체결 확정된 주문의 체결가를 브로커 조회값과 대조해 바로잡는다.

    폴링이 죽어 있는 동안 주문가(limit_price)가 체결가로 들어간 기록이 있어
    실현손익이 어긋난다. 브로커 합계로 귀속이 확정되는 경우만 고친다.
    """
    from execution.fill_manager import (_bucket_peers, _order_broker,
                                        _query_bucket_summary)
    from execution.fill_utils import bucket_key, resolve_bucket

    broker = _order_broker()
    if not hasattr(broker, "_get"):
        return []

    fixed = []
    with SessionLocal() as s:
        rows = (s.query(TradeLog)
                 .filter(TradeLog.status.in_(("filled", "partial")))
                 .filter(TradeLog.filled_price.isnot(None))
                 .order_by(TradeLog.id).all())
        for t in rows:
            day, symbol, side = bucket_key(t.created_at, t.symbol, t.side)
            try:
                summary, _rows1 = _query_bucket_summary(broker, day, symbol, side)
            except Exception as e:
                print(f"  [건너뜀] id={t.id} 조회 실패: {e}")
                continue
            peers = _bucket_peers(s, t)
            res = resolve_bucket([{"id": p.id, "qty": p.qty} for p in peers], summary)
            if not res["resolved"]:
                print(f"  [건너뜀] id={t.id} 귀속 불가: {res['reason']}")
                continue
            fill = res["fills"].get(t.id)
            if not fill or not fill["filled_price"]:
                continue
            old, new = float(t.filled_price), float(fill["filled_price"])
            if abs(old - new) <= tolerance:
                continue
            fixed.append({"id": t.id, "symbol": t.symbol, "side": t.side,
                          "qty": t.qty, "old": old, "new": new})
            if apply:
                t.filled_price = new
                raw = dict(t.raw_response or {})
                raw["sync_note"] = f"체결가 보정 {old:,.0f} -> {new:,.0f} (브로커 조회)"
                t.raw_response = raw
        if apply:
            s.commit()
    return fixed


if __name__ == "__main__":
    apply = "--apply" in sys.argv
    found = repair(apply=apply)
    tag = "[반영]" if apply else "[미리보기] DB 변경 없음 —"
    if not found:
        print("[OK] 오분류된 'error' 주문 없음")
    else:
        print(f"{tag} 상태 재분류 {len(found)}건 error -> unconfirmed")
        for c in found:
            print(f"  id={c['id']} {c['created_at']} {c['symbol']} {c['side']} "
                  f"{c['qty']}주")
            print(f"     사유: {c['error']}")

    print("\n체결가 대조 (브로커 조회값과 비교)")
    priced = verify_prices(apply=apply)
    if not priced:
        print("  [OK] 체결가 불일치 없음")
    else:
        print(f"{tag} 체결가 보정 {len(priced)}건")
        for c in priced:
            print(f"  id={c['id']} {c['symbol']} {c['side']} {c['qty']}주: "
                  f"{c['old']:,.0f} -> {c['new']:,.0f}")

    if apply:
        print("\n다음: python -c \"from execution.fill_manager import "
              "reconcile_fills; print(reconcile_fills(cancel_stale=False))\"")
    elif found or priced:
        print("\n실제 반영하려면: python -m scripts.repair_order_status --apply")
