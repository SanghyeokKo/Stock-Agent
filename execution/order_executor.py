"""주문 실행 모듈 — 시스템에서 브로커 주문 API를 호출하는 '유일한' 코드.

안전 원칙:
- 입력은 DB의 OrderProposal(pending)만 받는다. LLM 출력·Policy 객체 직접 수신 금지.
- 제안 상태 전이(pending→approved→executed/failed)가 곧 idempotency 잠금.
- 실행 직전 시세 재조회: 제안가 대비 ±2% 초과 괴리 시 자동 만료 (stale 가드).
- 사람이 승인 수량을 줄이는 것은 허용, 늘리는 것은 금지 (Risk 검증 우회 방지).
- KIS 모의투자 주문 TR: 매수 VTTC0802U / 매도 VTTC0801U (실전: TTTC…).
"""
from datetime import datetime, timezone

import requests

from db.database import SessionLocal
from db.models import OrderProposal, TradeLog

STALE_PCT = 2.0                      # 실행 직전 가격 괴리 허용 한도(%)


class ExecutionError(Exception):
    pass


class QtyOverrideError(ExecutionError):
    """사람이 조정한 승인 수량이 허용 범위를 벗어남 (주문 전에 걸러진다)."""


def resolve_approved_qty(proposed_qty: int, qty_override: int | None) -> int:
    """사람이 조정한 승인 수량을 검증해 실제 주문 수량으로 확정한다. (순수 함수)

    허용 범위는 1 ~ proposed_qty.

    ★ 상한을 두는 이유 — Risk 검증(주문금액 상한·단일종목 상한·최소현금 유지)은
      '제안 수량'을 전제로 통과했다. 수량을 줄이면 매수의 모든 검사가 단조적으로
      더 안전해지므로 재검증 없이 안전하지만, 늘리면 검증되지 않은 주문이 되어
      Risk 계층을 통째로 우회한다. UI 제한만으로는 막을 수 없어 여기서 막는다.

    ★ 0주를 막는 이유 — 0주 승인은 사실상 거부인데, 거부 경로에는 사유가 남고
      (복기용) 거부율 통계에 잡힌다. 0주를 '승인'으로 흘리면 아무 기록 없이
      거부한 셈이 되어 4주 검증 통계가 조용히 왜곡된다.
    """
    if qty_override is None:
        return proposed_qty
    if isinstance(qty_override, bool) or not isinstance(qty_override, int):
        raise QtyOverrideError(f"승인 수량은 정수여야 합니다: {qty_override!r}")
    if qty_override < 1:
        raise QtyOverrideError(
            "0주는 승인이 아니라 거부입니다 — 거부 버튼을 사용하세요 "
            "(사유가 복기 기록에 남습니다)")
    if qty_override > proposed_qty:
        raise QtyOverrideError(
            f"승인 수량 {qty_override}주가 제안 수량 {proposed_qty}주를 초과합니다. "
            f"Risk 검증은 제안 수량 기준으로 통과했으므로 증량은 허용되지 않습니다")
    return qty_override


class AmbiguousSubmitError(ExecutionError):
    """주문이 브로커에 접수됐는지 알 수 없는 실패 (타임아웃·연결끊김·5xx).

    ★ 이것을 '주문 거부'와 같이 취급하면 안 된다.
      요청이 이미 거래소까지 갔는데 응답만 못 받았을 수 있어서,
      실제로는 체결됐는데 시스템에는 '오류'로 남는다. (실제 발생했던 버그:
      2026-08-04 005930 손절 매도 11주가 체결됐는데 '오류'로 기록됨)
    """


def _now():
    return datetime.now(timezone.utc)


def _brokers():
    try:
        from brokers.factory import get_order_broker, get_quote_broker
        return get_order_broker(), get_quote_broker()
    except ImportError:
        from brokers.factory import get_broker
        return get_broker(), get_broker()


def _get_hashkey(broker, body: dict) -> str | None:
    """KIS 주문 body 해시키 (실패 시 None — 일부 환경에선 선택)."""
    try:
        resp = requests.post(
            f"{broker.base}/uapi/hashkey",
            headers={"content-type": "application/json; charset=utf-8",
                     "appkey": broker.app_key, "appsecret": broker.app_secret},
            json=body, timeout=10,
        )
        return resp.json().get("HASH")
    except Exception:
        return None


def _submit_kis(broker, side: str, symbol: str, qty: int, price: int) -> dict:
    from config import settings
    tr_id = "VTTC0802U" if side == "BUY" else "VTTC0801U"   # 모의투자 현금 매수/매도
    body = {
        "CANO": settings.KIS_ACCOUNT_NO,
        "ACNT_PRDT_CD": settings.KIS_ACCOUNT_PRDT,
        "PDNO": symbol,
        "ORD_DVSN": "00",                 # 지정가 (설계: 시장가 금지)
        "ORD_QTY": str(qty),
        "ORD_UNPR": str(price),
    }
    headers = broker._headers(tr_id)
    hashkey = _get_hashkey(broker, body)
    if hashkey:
        headers["hashkey"] = hashkey
    try:
        resp = requests.post(
            f"{broker.base}/uapi/domestic-stock/v1/trading/order-cash",
            headers=headers, json=body, timeout=10,
        )
    except (requests.Timeout, requests.ConnectionError) as e:
        # 요청이 나갔는지, 나갔다면 접수됐는지 알 수 없다 → 거부로 단정 금지
        raise AmbiguousSubmitError(f"주문 전송 응답 없음 ({type(e).__name__}): {e}")
    if resp.status_code >= 500:
        raise AmbiguousSubmitError(f"브로커 5xx 응답 — 접수 여부 불명: {resp.status_code}")
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError as e:
        raise AmbiguousSubmitError(f"주문 응답 해석 실패 — 접수 여부 불명: {e}")
    if data.get("rt_cd") != "0":
        raise ExecutionError(f"KIS 주문 거부: {data.get('msg1', data)}")
    return data


def execute_proposal(proposal_id: int, decided_by: str = "user",
                     qty_override: int | None = None) -> dict:
    """승인된 제안을 주문으로 실행. 모든 단계는 원자적 상태 전이로 보호된다.

    qty_override: 사람이 승인 화면에서 줄인 수량 (None = 제안 전량).
      줄인 나머지는 별도로 추적하지 않는다. 다음 사이클이 실제 보유량에서
      목표비중 편차를 다시 계산하므로, 편차가 남아 있으면 후보가 다시 생성된다.
    """
    order_broker, quote_broker = _brokers()

    with SessionLocal() as s:
        p = s.get(OrderProposal, proposal_id)
        if not p:
            raise ExecutionError("제안 없음")

        # ── idempotency: pending이 아닌 제안은 절대 재실행하지 않음 ──
        if p.status != "pending":
            raise ExecutionError(f"이미 처리된 제안 (status={p.status})")

        # ── 승인 수량 확정: 상태를 건드리기 전에 검증한다 ──
        order_qty = resolve_approved_qty(p.qty, qty_override)

        # ── 만료 확인 ──
        if p.expires_at and _now() > p.expires_at:
            p.status = "expired"
            s.commit()
            raise ExecutionError("승인 대기 만료 (기본값: 실행 안 함)")

        # ── 중복 주문 2차 방어: 같은 proposal의 trade_log 존재 여부 ──
        if s.query(TradeLog).filter_by(proposal_id=p.id).first():
            p.status = "executed"
            s.commit()
            raise ExecutionError("이미 주문 기록이 존재 (중복 차단)")

        # ── stale 가드: 실행 직전 시세 재조회 ──
        try:
            cur = quote_broker.get_domestic_quote(p.symbol).price
        except Exception as e:
            raise ExecutionError(f"실행 전 시세 확인 실패 — 주문 중단: {e}")
        drift = abs(cur - p.limit_price) / p.limit_price * 100
        if drift > STALE_PCT:
            p.status = "expired"
            s.commit()
            raise ExecutionError(
                f"가격 괴리 {drift:.1f}% > {STALE_PCT}% — 제안 자동 만료 "
                f"(제안가 {p.limit_price:,} vs 현재 {cur:,.0f})")

        # ── 상태 잠금 후 주문 ──
        # approved_qty는 항상 남긴다(전량 승인이어도). '조정 안 함'과
        # '컬럼이 비어 있음'을 나중에 구분할 수 있어야 복기가 가능하다.
        p.status, p.decided_at = "approved", _now()
        p.approved_qty = order_qty
        s.commit()

        try:
            if hasattr(order_broker, "_get"):          # KIS
                data = _submit_kis(order_broker, p.side, p.symbol, order_qty,
                                   p.limit_price)
                order_no = (data.get("output") or {}).get("ODNO", "")
                # 지정가 주문은 주문가 근처에서 체결되므로 주문가를 잠정 체결가로 기록.
                # 이후 reconcile이 실제 체결가를 조회하면 덮어쓴다. (실현손익 즉시 계산 가능)
                log = TradeLog(proposal_id=p.id, broker_order_id=order_no,
                               symbol=p.symbol, side=p.side, qty=order_qty,
                               filled_price=p.limit_price, status="submitted",
                               raw_response=data)
            else:                                       # mock: 가상 체결
                log = TradeLog(proposal_id=p.id, broker_order_id=f"MOCK-{p.id}",
                               symbol=p.symbol, side=p.side, qty=order_qty,
                               filled_price=p.limit_price, status="simulated",
                               raw_response={"mock": True})
            p.status = "executed"
            s.add(log)
            s.commit()
            return {"ok": True, "proposal_id": p.id, "decided_by": decided_by,
                    "broker_order_id": log.broker_order_id, "status": log.status,
                    "qty": order_qty, "proposed_qty": p.qty,
                    "partial": order_qty < p.qty}
        except Exception as e:
            # ── 브로커가 명시적으로 거부한 것만 'error' ──
            # 접수 여부가 불명(타임아웃·5xx)이면 'unconfirmed'로 남겨
            # fill_manager가 계속 대조하게 한다. '오류'로 덮으면
            # 실제 체결된 주문이 장부에서 통째로 사라진다.
            ambiguous = isinstance(e, AmbiguousSubmitError)
            p.status = "failed" if not ambiguous else "submit_unconfirmed"
            s.add(TradeLog(proposal_id=p.id, symbol=p.symbol, side=p.side,
                           qty=order_qty,
                           status="unconfirmed" if ambiguous else "error",
                           raw_response={"error": str(e),
                                         "ambiguous": ambiguous,
                                         "sync_note": (
                                             "주문 접수 여부 불명 — 체결 대조 대기"
                                             if ambiguous else "브로커 주문 거부")}))
            s.commit()
            if ambiguous:
                raise AmbiguousSubmitError(
                    f"주문 접수 여부 확인 불가 — 계좌 확인 필요: {e}")
            raise ExecutionError(f"주문 실행 실패: {e}")
