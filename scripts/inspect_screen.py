"""스크리닝 진단 CLI — 발굴 0건의 원인을 LLM 호출 없이 확인한다.

    python -m scripts.inspect_screen

'스크리닝 통과 후보 없음'은 세 가지를 같은 문구로 덮는다:
  ① 유니버스를 잘못 받았다 (거래대금 랭킹 실패 → 종목코드순 소형주 40개)
  ② 시세가 전멸했다
  ③ 필터가 실제로 다 걸렀다 — 이것만이 '정상적인 0건'이다
이 스크립트는 셋을 구분해 보여준다. 주문·전략 변경은 하지 않는다(읽기 전용).
"""
import sys

from db.database import SessionLocal
from db.models import Strategy
from discovery.screener import ScreenCriteria, screen


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 8

    with SessionLocal() as s:
        strat = s.query(Strategy).filter_by(is_active=True).first()
        held = set((strat.targets or {}) if strat else {})

    criteria = ScreenCriteria(max_candidates=limit, exclude_held=True)
    print(f"기준: 가격 {criteria.min_price:,}~{criteria.max_price:,}원 · "
          f"당일등락 {criteria.min_daily_change}~{criteria.max_daily_change}% · "
          f"PER {criteria.min_per}~{criteria.max_per} · PBR ≤{criteria.max_pbr} · "
          f"재무지표필수={criteria.require_fundamentals}")
    print(f"보유(제외 대상): {sorted(held) or '(없음)'}\n조회 중…\n")

    candidates, r = screen(criteria, held_symbols=held)

    # ── 1. 유니버스 ──
    print(f"[1] 유니버스: {r.universe_source} {r.universe_count}종목")
    if r.universe_degraded:
        print(f"  ⚠️ 거래대금 상위가 아닙니다 — 종목코드 오름차순 폴백")
        print(f"     사유: {r.universe_error}")
        print(f"     이 상태의 0건은 '후보가 없는 날'이 아니라 '엉뚱한 종목을 본 날'입니다")

    # ── 2. 단계별 탈락 ──
    print(f"\n[2] 스캔 {r.scanned}종목 → 통과 {r.passed}종목")
    if r.quote_fallback:
        print(f"  시세 {r.quote_fallback}종목은 KIS 폴백으로 받음 (토스 실패)")
    if r.stopped_early:
        print(f"  (후보 {limit}개를 채워 조기 종료 — 나머지는 미조회)")
    for reason, n in sorted(r.dropped.items(), key=lambda kv: -kv[1]):
        print(f"  {reason:28s} {n:3d}건")
        for ex in r.samples.get(reason, []):
            print(f"      · {ex}")

    # ── 3. 시세 실패 ──
    if r.quote_errors:
        print(f"\n[3] 시세 조회 실패 상세")
        for sym, err in r.quote_errors.items():
            print(f"  {sym}  {err}")

    # ── 4. 통과 후보 ──
    print(f"\n[4] 통과 후보 {len(candidates)}건")
    for c in candidates:
        print(f"  {c.name}({c.symbol}) {c.price:,.0f}원 {c.change_rate:+.2f}% "
              f"| {', '.join(c.screen_reasons)}")
    if not candidates:
        print("  (없음)")


if __name__ == "__main__":
    main()
