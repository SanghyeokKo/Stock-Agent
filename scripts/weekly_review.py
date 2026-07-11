"""주간 복기 리포트 — Gate 2(dry_run→approval 승격)의 증빙 문서.

집계: 사이클 수, 판단 분포, LLM 게이트 통과율, 가상 손익(1d/5d), 손익비,
KOSPI 벤치마크 대비, 복기 미작성 건 경고.
실행: python -m scripts.weekly_review   → reports/weekly_YYYY-MM-DD.md 생성
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db.database import SessionLocal
from db.models import DecisionLog

WINDOW_DAYS = 7


def _kospi_change(days: int) -> float | None:
    try:
        from brokers.market import get_index_series
        series = get_index_series("0001", days + 10)
        if len(series) >= 2:
            first, last = series[0]["value"], series[-1]["value"]
            return round((last - first) / first * 100, 2)
    except Exception:
        pass
    return None


def build_report() -> str:
    since = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    with SessionLocal() as s:
        rows = (s.query(DecisionLog)
                 .filter(DecisionLog.created_at >= since)
                 .order_by(DecisionLog.id).all())

        actions = Counter(d.final_action for d in rows)
        fills = [(d, f, o) for d in rows for f, o in
                 zip(d.virtual_fills or [], d.outcomes or [])]

        # LLM 게이트 통과율
        gate_total = gate_pass = 0
        for d in rows:
            for st in (d.llm_analysis or {}).get("stocks", []):
                gate_total += 1
                gate_pass += 1 if st.get("gate_passed") else 0

        # 손익 집계 (5d 기준)
        pnls_5d = [o.get("pnl_5d") for _, _, o in fills if o.get("pnl_5d") is not None]
        wins = [p for p in pnls_5d if p > 0]
        losses = [abs(p) for p in pnls_5d if p < 0]
        profit_factor = (round(sum(wins) / len(wins) / (sum(losses) / len(losses)), 2)
                         if wins and losses else None)

        missing_review = [d.id for d in rows
                          if (d.virtual_fills or []) and not (d.review_note or "").strip()]

    kospi = _kospi_change(WINDOW_DAYS)
    avg5 = round(sum(pnls_5d) / len(pnls_5d), 2) if pnls_5d else None

    lines = [
        f"# 주간 복기 리포트 — {datetime.now().strftime('%Y-%m-%d')}",
        f"\n집계 구간: 최근 {WINDOW_DAYS}일 · 사이클 {len(rows)}건\n",
        "## 판단 분포",
        *[f"- {k}: {v}건" for k, v in actions.most_common()],
        "\n## LLM 6문 게이트",
        (f"- 통과율: {gate_pass}/{gate_total} "
         f"({round(gate_pass/gate_total*100,1) if gate_total else 0}%)"),
        "\n## 가상 손익 (5거래일 기준)",
        f"- 평가 대상 체결: {len(pnls_5d)}건 / 평균 손익률: "
        f"{avg5 if avg5 is not None else '데이터 부족'}%",
        f"- 승률: {len(wins)}/{len(pnls_5d) or 1} · "
        f"손익비(평균이익/평균손실): {profit_factor if profit_factor else '계산 불가'}",
        f"- 벤치마크(KOSPI {WINDOW_DAYS}일): "
        f"{kospi if kospi is not None else '조회 실패'}%",
        "\n## ⚠️ 복기 미작성 (Gate 2 조건: 손실/체결 건 전수 복기)",
        (f"- decision_id: {missing_review}" if missing_review else "- 없음 ✅"),
        "\n---",
        "손익비 ≥ 1.0 과 벤치마크 비교를 승격 판단의 우선 지표로 볼 것 (승률 아님).",
        "체결 성과가 비어 있으면 먼저 `python -m scripts.backfill_outcomes` 실행.",
    ]
    return "\n".join(lines)


def main():
    report = build_report()
    out_dir = Path("reports")
    out_dir.mkdir(exist_ok=True)
    path = out_dir / f"weekly_{datetime.now().strftime('%Y-%m-%d')}.md"
    path.write_text(report, encoding="utf-8")
    print(report)
    print(f"\n📄 저장: {path}")


if __name__ == "__main__":
    main()
