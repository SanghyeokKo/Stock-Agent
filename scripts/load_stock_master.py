"""종목 마스터 적재 — pykrx로 코스피/코스닥 전 종목을 DB에 넣는다.

한 번 실행하면 전 종목 한국어 검색 + LLM 화이트리스트가 동시에 해결된다.
실행: pip install pykrx && python -m scripts.load_stock_master
"""
from datetime import datetime
from dotenv import load_dotenv
load_dotenv() 

from db.database import SessionLocal, init_db
from db.models import StockMaster


def load():
    try:
        from pykrx import stock
    except ImportError:
        raise SystemExit("pykrx 필요: pip install pykrx")

    today = datetime.now().strftime("%Y%m%d")
    rows = []
    for market in ("KOSPI", "KOSDAQ"):
        tickers = stock.get_market_ticker_list(today, market=market)
        for t in tickers:
            name = stock.get_market_ticker_name(t)
            # 스팩·우선주·리츠 등 제외 (자동매매 유니버스에서 배제)
            if any(k in name for k in ("스팩", "우선주")) or t.endswith(("5", "7", "9")):
                tradable = False
            else:
                tradable = True
            rows.append({"symbol": t, "name": name, "market": market,
                         "is_tradable": tradable})
        print(f"  {market}: {len(tickers)}종목")

    init_db()
    with SessionLocal() as s:
        for r in rows:
            existing = s.get(StockMaster, r["symbol"])
            if existing:
                existing.name, existing.market = r["name"], r["market"]
                existing.is_tradable = r["is_tradable"]
            else:
                s.add(StockMaster(**r))
        s.commit()
    print(f"✅ 종목 마스터 {len(rows)}건 적재 완료")


if __name__ == "__main__":
    load()
