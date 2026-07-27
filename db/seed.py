"""초기 데이터 — 지표 화이트리스트 + 기본 전략 + 기본 규칙(DSL로 이관).

실행: python -m db.seed
"""
from db.database import SessionLocal, init_db
from db.models import MetricRegistry, Strategy, StrategyRuleRow

METRICS = [
    ("per", "주가수익비율", "kis_fundamentals"),
    ("per_vs_sector", "업종 평균 대비 PER 배율", "kis_fundamentals"),
    ("pbr", "주가순자산비율", "kis_fundamentals"),
    ("daily_change_pct", "당일 등락률(%)", "quote"),
    ("drawdown_from_avg", "평단 대비 손익률(%)", "balance"),
    ("weight_pct", "포트폴리오 내 비중(%)", "balance"),
    ("days_since_last_trade", "마지막 매매 후 경과일", "trade_logs"),
    ("ma20_deviation_pct", "20일 이평 이격도(%)", "candles"),
    ("news_sentiment", "뉴스 감성 스코어", "analysis"),
    ("market_daily_change_pct", "시장(KOSPI) 당일 등락률(%)", "quote"),
    ("per", "주가수익비율(PER)", "fundamentals"),
    ("pbr", "주가순자산비율(PBR)", "fundamentals"),
    ("roe", "자기자본이익률(ROE, %)", "fundamentals"),
    ("per_vs_sector", "업종 평균 대비 PER 배율", "fundamentals"),
    ("drawdown_from_peak", "매수 후 고점 대비 하락률(%) — 트레일링 스톱용", "tracker"),
]

BASE_RULES = [
    dict(name="급등 추격 금지", rule_type="entry_filter", priority=10,
         conditions=[{"metric": "daily_change_pct", "operator": ">", "value": 5.0}],
         action_params={}),
    dict(name="손절선 -7%", rule_type="exit_trigger", priority=10,
         conditions=[{"metric": "drawdown_from_avg", "operator": "<=", "value": -7.0}],
         action_params={"sell_scope": "full"}),
    dict(name="종목 쿨다운 3일", rule_type="entry_filter", priority=20,
         conditions=[{"metric": "days_since_last_trade", "operator": "<", "value": 3.0}],
         action_params={}),
    dict(name="시장 급락 시 전체 정지", rule_type="veto", priority=1,
         conditions=[{"metric": "market_daily_change_pct", "operator": "<=", "value": -3.0}],
         action_params={}),
]


def seed():
    init_db()
    with SessionLocal() as s:
        for m, desc, src in METRICS:
            if not s.get(MetricRegistry, m):
                s.add(MetricRegistry(metric=m, description=desc, data_source=src))

        if not s.query(Strategy).first():
            s.add(Strategy(
                mode="dry_run", version=1, is_active=True,
                targets={"005930": 30.0, "000660": 20.0},   # 현금 50%는 암묵
                params={"drift_threshold_pct": 5.0, "slippage_pct": 0.5},
                risk_limits={"max_weight_per_stock": 30.0, "max_order_amount": 1_000_000,
                             "daily_order_limit": 5, "min_cash_pct": 10.0},
            ))

        if not s.query(StrategyRuleRow).first():
            for r in BASE_RULES:
                s.add(StrategyRuleRow(**r, source="base_strategy", status="active"))
        s.commit()
    print("✅ seed 완료: 지표 10종 / 기본 전략 1건 / 기본 규칙 4건(active)")


if __name__ == "__main__":
    seed()
