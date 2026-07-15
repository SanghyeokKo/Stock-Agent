"""Step B 마이그레이션 — position_peaks 테이블 생성 + 신규 지표 등록.

실행: python -m scripts.migrate_step_b
"""
from db.database import SessionLocal, init_db
from db.models import MetricRegistry

NEW_METRICS = [
    ("per", "주가수익비율(PER)", "fundamentals"),
    ("pbr", "주가순자산비율(PBR)", "fundamentals"),
    ("roe", "자기자본이익률(ROE, %)", "fundamentals"),
    ("per_vs_sector", "업종 평균 대비 PER 배율", "fundamentals"),
    ("drawdown_from_peak", "매수 후 고점 대비 하락률(%) — 트레일링 스톱용", "tracker"),
]


def migrate():
    import db.position_tracker  # noqa: F401 — 테이블 등록
    init_db()                   # position_peaks 생성 (신규 테이블만)
    with SessionLocal() as s:
        for m, desc, src in NEW_METRICS:
            if not s.get(MetricRegistry, m):
                s.add(MetricRegistry(metric=m, description=desc, data_source=src))
        s.commit()
    print("✅ position_peaks 테이블 + 신규 지표(per/pbr/roe/per_vs_sector/drawdown_from_peak) 준비 완료")


if __name__ == "__main__":
    migrate()
