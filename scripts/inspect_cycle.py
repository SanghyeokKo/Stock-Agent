"""사이클 진단 — 마지막 판단 로그를 한 번에 훑는다.

운영 관찰 기간(approval 4주) 동안 매일 쓰는 도구.
"왜 이런 판단이 나왔는가"를 한 화면에서 확인한다.

사용:
    python -m scripts.inspect_cycle          # 최신 1건
    python -m scripts.inspect_cycle 3        # 최근 3건
"""
import json
import sys

from db.database import SessionLocal
from db.models import DecisionLog

# 시그널에서 눈여겨볼 지표 (규칙이 실제로 쓰는 것들)
KEY_METRICS = [
    "current_price", "weight_pct", "target_weight_pct", "drift_pct",
    "daily_change_pct", "drawdown_from_avg", "drawdown_from_peak",
    "per", "pbr", "roe", "per_vs_sector", "news_sentiment",
    "days_since_last_trade",
]


def _mark(v):
    """None이면 눈에 띄게 표시 — 지표가 비면 규칙이 조용히 죽는다."""
    return "❌ None" if v is None else v


def _short_url(u: str, n: int = 60) -> str:
    return u if len(u) <= n else u[:n] + "…"


def inspect(d: DecisionLog):
    print("=" * 72)
    print(f"#{d.id}  {d.created_at}  v{d.strategy_version}")
    print(f"최종 판단: {d.final_action}")

    collected = d.collected_data or {}
    signals = d.signals or {}
    llm = d.llm_analysis or {}

    # ── 1. 시세 수집 상태 ────────────────────────────
    qh = collected.get("quote_health")
    print("\n[1] 시세 수집")
    if qh:
        print(f"  성공 {qh.get('ok')}/{qh.get('total')}"
              f"  실패 {qh.get('failed')}"
              f"  KIS폴백 {qh.get('fallback_used')}")
        if qh.get("first_error"):
            print(f"  ⚠️ 오류: {qh['first_error'][:200]}")
    else:
        print("  (quote_health 없음 — 수정 전 로그이거나 패치 미적용)")

    # ── 2. 종목별 지표 (None이면 규칙이 휴면) ──────────
    print("\n[2] 종목 지표  ※ None인 지표를 쓰는 규칙은 발동하지 않음")
    for sym, m in (signals.get("symbols") or {}).items():
        print(f"  {sym}")
        for k in KEY_METRICS:
            if k in m:
                print(f"    {k:24s} {_mark(m[k])}")

    # ── 3. LLM 분석 + 6문 게이트 ──────────────────────
    news_used = llm.get("news_used") or {}
    print("\n[3] LLM 분석")
    print(f"  model: {llm.get('model')}")
    print(f"  summary: {(llm.get('market_summary') or '')[:120]}")
    for st in llm.get("stocks", []):
        print(f"\n  ▸ {st.get('symbol')}  "
              f"sentiment={st.get('sentiment')}  "
              f"confidence={st.get('confidence')}  "
              f"effective={st.get('effective_confidence')}  "
              f"gate={'통과' if st.get('gate_passed') else '탈락'}")
        checks = st.get("gate_checks") or {}
        failed = [k for k, v in checks.items() if not v]
        if failed:
            print(f"    ❌ 탈락 항목: {failed}")
        # 위험문구는 '무엇이 걸렸는지'를 봐야 오탐 판별이 된다
        for h in st.get("forbidden_hits") or []:
            print(f"    ⚠️ 위험문구 매칭 → {h}")

        # 인용 근거 — 번호 방식(신규)과 URL 방식(구버전) 모두 표시
        ids = st.get("evidence_ids") or []
        urls = st.get("evidence_urls") or []
        if ids:
            print(f"    인용 근거 {len(ids)}건")
            for i in ids:
                item = news_used.get(i)
                if item:
                    # 시황 기사를 개별 종목 감성 근거로 인용한 경우 눈에 띄게 한다
                    mw = " ⚠️시황" if item.get("is_market_wide") else ""
                    print(f"      {i}{mw}  {item['title'][:50]}")
                else:
                    print(f"      {i}  ⚠️ 수집 목록에 없는 번호 (환각)")
        elif urls:
            print(f"    인용 URL {len(urls)}건 (구버전 형식)")
            for u in urls[:3]:
                print(f"      - {_short_url(u)}")

        for field, need in (("reasoning", 50), ("counter_evidence", 30),
                            ("invalidation_condition", 20), ("max_loss_scenario", 20)):
            val = st.get(field) or ""
            flag = "OK" if len(val) >= need else f"❌ {len(val)}/{need}자"
            print(f"    {field:24s} {flag}")
            # 원문 전체를 보여준다 — 요약본만으로는 게이트 오탐을 눈으로 못 잡는다
            if val:
                print(f"      └ {val}")

    # ── 4. 휴면 규칙 ─────────────────────────────────
    dormant = llm.get("dormant_rules") or []
    print(f"\n[4] 휴면 규칙: {dormant if dormant else '없음 ✅'}")

    # ── 5. Policy 감사 로그 (왜 후보가 걸러졌나) ────────
    audit = d.policy_audit or []
    print(f"\n[5] Policy 감사 ({len(audit)}건)")
    if not audit:
        print("  (비어 있음 — 애초에 주문 후보가 생성되지 않았다는 뜻)")
    for a in audit:
        print(f"  {json.dumps(a, ensure_ascii=False)}")

    # ── 6. Risk 검증 ─────────────────────────────────
    rc = d.risk_checks or []
    print(f"\n[6] Risk 검증 ({len(rc)}건)")
    for r in rc:
        print(f"  {r.get('symbol')} {r.get('side')} {r.get('qty')}주 "
              f"@ {r.get('limit_price')} → {'통과' if r.get('passed') else '거부'}")
        if not r.get("passed"):
            bad = [k for k, v in (r.get("checks") or {}).items() if not v]
            print(f"    거부 항목: {bad}")

    print(f"\n[7] 복기 메모: {d.review_note or '(미작성)'}")

    # ── 8. LLM이 실제로 본 뉴스 ────────────────────────
    print(f"\n[8] LLM이 본 뉴스 ({len(news_used)}건)")
    if not news_used:
        print("  (없음 — 뉴스 수집 실패이거나 패치 미적용)")
    for nid, it in news_used.items():
        src = ""
        try:
            from urllib.parse import urlparse
            src = (urlparse(it.get("url", "")).netloc or "").replace("www.", "")
        except Exception:
            pass
        tag = " [시황]" if it.get("is_market_wide") else ""
        # 여러 종목이 함께 문 기사 — 고유 기사가 없어 부득이 공유된 경우다
        syms = it.get("symbols") or [it.get("symbol")]
        if len(syms) > 1:
            tag += " [공통]"
        print(f"  {nid} [{', '.join(str(s) for s in syms)}]{tag} "
              f"{it.get('title', '')[:50]}")
        print(f"       {src}  {it.get('published_at', '')}")

    # 수집 실패는 '기사가 없는 날'과 겉보기가 같다 — 반드시 구분해서 보여준다
    for sym, err in (llm.get("news_errors") or {}).items():
        print(f"  ⚠️ 뉴스 수집 실패 [{sym}] {err}")

    # ── 9. 같은 기사, 반대 감성 ────────────────────────
    conflicts = llm.get("shared_evidence_conflicts") or []
    if conflicts:
        print(f"\n[9] 같은 기사에 상반된 감성 ({len(conflicts)}건)")
        print("  ※ 비교 기사라면 정상일 수 있습니다. reasoning에 차이의 근거가 있는지 보세요")
        for c in conflicts:
            pairs = ", ".join(f"{s} {v:+.2f}" for s, v in c["sentiments"].items())
            print(f"  {c['news_id']} {c['title'][:50]}")
            print(f"       {pairs}")


def inspect_orders(s):
    """[10] 주문 상태 불일치 — 브로커와 장부가 어긋난 주문을 올린다.

    무인 운영에서 가장 놓치기 쉬운 것이 '접수'인 채로 굳은 주문이다.
    실제 계좌에는 체결돼 있는데 장부만 모르는 상태라, 보유수량·실현손익이
    조용히 틀어진다. 매일 눈에 띄게 찍는다.
    """
    from db.models import OrderProposal, TradeLog
    from execution.fill_utils import should_escalate

    rows = (s.query(TradeLog)
             .filter(TradeLog.status.in_(("submitted", "partial", "unconfirmed")))
             .order_by(TradeLog.id).all())
    # 사람이 승인 단계에서 수량을 줄였는지 — 부분체결과 헷갈리지 않게 따로 표시
    proposed = {}
    pids = [t.proposal_id for t in rows if t.proposal_id]
    if pids:
        for p in s.query(OrderProposal).filter(OrderProposal.id.in_(pids)).all():
            proposed[p.id] = p.qty
    print("\n" + "=" * 72)
    print("[10] 주문 상태 점검")
    if not rows:
        print("  미확정 주문 없음 ✅")
        return

    for t in rows:
        stale = should_escalate(t.created_at)
        flag = "❗확인필요" if (t.status == "unconfirmed" or stale) else "  진행중"
        note = (t.raw_response or {}).get("sync_note", "")
        prop_qty = proposed.get(t.proposal_id)
        cut = (f"  (사람이 조정: 제안 {prop_qty}주 → 승인 {t.qty}주)"
               if prop_qty and prop_qty > t.qty else "")
        print(f"  {flag} id={t.id} {t.created_at:%Y-%m-%d %H:%M} "
              f"{t.symbol} {t.side} {t.filled_qty}/{t.qty}주 status={t.status}{cut}")
        print(f"          최종확인={t.last_checked_at or '없음'}  {note}")
        if stale and t.status != "unconfirmed":
            print("          ※ 주문일이 지났는데 미확정 — 브로커 대조가 실패하고 있습니다")


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    with SessionLocal() as s:
        rows = (s.query(DecisionLog)
                 .order_by(DecisionLog.id.desc()).limit(n).all())
        if not rows:
            print("판단 로그가 없습니다.")
        else:
            for d in reversed(rows):
                inspect(d)
        inspect_orders(s)


if __name__ == "__main__":
    main()
