"""종목 마스터에 업종 정보 채우기 — per_vs_sector 지표를 쓰려면 필요.

KIS 시세 TR의 업종명(bstp_kor_isnm)을 이용해 stock_master.sector를 채운다.
전 종목은 시간이 오래 걸리므로 --limit 으로 나눠 실행 가능.
실행: python -m scripts.enrich_sectors            (기본 200종목)
      python -m scripts.enrich_sectors --all      (전 종목, 수십 분)
"""
import sys
import time

from brokers.fundamentals import get_fundamentals
from db.database import SessionLocal
from db.models import StockMaster


def enrich(limit: int | None = 200):
    with SessionLocal() as s:
        q = (s.query(StockMaster)
              .filter(StockMaster.is_tradable.is_(True))
              .filter((StockMaster.sector == "") | (StockMaster.sector.is_(None))))
        rows = q.limit(limit).all() if limit else q.all()
        total = len(rows)
        print(f"업종 미채움 종목 {total}건 처리 시작…")

        done = 0
        for i, r in enumerate(rows, 1):
            f = get_fundamentals(r.symbol)
            sector = f.get("sector_code")
            if sector:
                r.sector = sector
                done += 1
            if i % 20 == 0:
                s.commit()
                print(f"  {i}/{total} …")
            time.sleep(0.35)
        s.commit()
    print(f"✅ 업종 채움 완료: {done}/{total}")


if __name__ == "__main__":
    enrich(None if "--all" in sys.argv else 200)
