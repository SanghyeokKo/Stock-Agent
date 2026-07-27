"""시세 조회 복원력 계층 — 시세 브로커 실패 시 주문 브로커(KIS)로 폴백.

배경:
- 시세는 토스, 주문은 KIS로 분리했는데 토스가 IP 허용목록 기반이라
  공인 IP가 바뀌면 403으로 전면 실패한다 (유동 IP 환경에서 반복 발생).
- 시세가 전멸하면 매수 후보가 생성되지 않아 사이클이 'no_action'으로 끝난다.
  즉 '데이터 실패'가 '할 일 없음'과 구분되지 않는다 — 무인 운영에서 가장 위험한 형태.

따라서 시세는 단일 실패점을 두지 않는다:
  1순위 시세 브로커(토스) → 실패 시 2순위 주문 브로커(KIS)
KIS는 주문/잔고 때문에 어차피 항상 연결되어 있으므로 추가 비용이 없다.

성능 주의:
- 시세 브로커가 이미 죽은 것이 확인되면(배치 실패) 종목마다 재시도하지 않는다.
  토스는 호출마다 OAuth 토큰을 받으므로, 죽은 브로커에 종목 수만큼 재시도하면
  사이클이 눈에 띄게 느려진다.
"""
from typing import Optional


def _quote_broker():
    from brokers import factory
    fn = getattr(factory, "get_quote_broker", None) or getattr(factory, "get_broker")
    return fn()


def _order_broker():
    from brokers import factory
    for name in ("get_order_broker", "get_broker"):
        fn = getattr(factory, name, None)
        if fn:
            return fn()
    raise RuntimeError("brokers.factory에 get_broker/get_order_broker가 없음")


def _from_order_broker(symbol: str, prior_errors: list[str]) -> dict:
    try:
        q = _order_broker().get_domestic_quote(symbol)
        return {"price": q.price, "change_rate": q.change_rate,
                "name": getattr(q, "name", symbol),
                "source": "order_broker_fallback", "error": None}
    except Exception as e:
        prior_errors.append(f"order_broker: {e}")
        return {"price": None, "change_rate": None, "name": symbol,
                "source": None, "error": " | ".join(prior_errors)}


def get_quote_resilient(symbol: str, skip_quote_broker: bool = False) -> dict:
    """단일 종목 시세. 반환: {price, change_rate, name, source, error}.

    skip_quote_broker=True 면 1순위를 건너뛰고 바로 KIS로 간다
    (이미 시세 브로커가 죽은 것이 확인된 경우).
    price가 None이면 두 경로 모두 실패한 것이며 error에 사유가 남는다.
    """
    errors: list[str] = []

    if not skip_quote_broker:
        try:
            q = _quote_broker().get_domestic_quote(symbol)
            return {"price": q.price, "change_rate": q.change_rate,
                    "name": getattr(q, "name", symbol),
                    "source": "quote_broker", "error": None}
        except Exception as e:
            errors.append(f"quote_broker: {e}")

    return _from_order_broker(symbol, errors)


def get_quotes_resilient(symbols: list[str], pause: float = 0.0) -> dict[str, dict]:
    """여러 종목 시세. 시세 브로커의 일괄 조회를 우선 쓰고, 빠진 종목만 폴백."""
    import time

    out: dict[str, dict] = {}
    remaining = list(symbols)
    if not remaining:
        return out

    quote_broker_alive = True
    batch_error: Optional[str] = None

    # 시세 브로커가 일괄 조회를 지원하면 한 번에 (토스 /prices: 최대 200종목)
    try:
        qb = _quote_broker()
        if hasattr(qb, "get_quotes_batch"):
            batch = qb.get_quotes_batch(remaining) or {}
            for sym, v in batch.items():
                if v.get("price") is not None:
                    out[sym] = {**v, "source": "quote_broker", "error": None}
            remaining = [s for s in remaining if s not in out]
    except Exception as e:
        quote_broker_alive = False           # 죽은 브로커에 종목마다 재시도하지 않는다
        batch_error = f"quote_broker(batch): {e}"

    for i, sym in enumerate(remaining):
        q = get_quote_resilient(sym, skip_quote_broker=not quote_broker_alive)
        if q.get("price") is None and batch_error and q.get("error"):
            q["error"] = f"{batch_error} | {q['error']}"
        out[sym] = q
        if pause and i < len(remaining) - 1:
            time.sleep(pause)
    return out


def summarize_quote_health(quotes: dict[str, dict]) -> dict:
    """시세 수집 상태 요약 — 사이클이 중단 여부를 판단하는 근거."""
    total = len(quotes)
    ok = [s for s, q in quotes.items() if q.get("price") is not None]
    failed = [s for s, q in quotes.items() if q.get("price") is None]
    fallback = [s for s, q in quotes.items()
                if q.get("source") == "order_broker_fallback"]
    first_error: Optional[str] = None
    for s in failed:
        if quotes[s].get("error"):
            first_error = quotes[s]["error"]
            break
    return {"total": total, "ok": len(ok), "failed": failed,
            "fallback_used": fallback, "all_failed": total > 0 and not ok,
            "first_error": first_error}
