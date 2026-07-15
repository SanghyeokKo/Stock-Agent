import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { endpoints } from "../api/client.js";
import { Card } from "../components/Card.jsx";
import CandleChart from "../components/CandleChart.jsx";
import Sparkline from "../components/Sparkline.jsx";
import { won, pct, signColor } from "../lib/format.js";

// 실시간 리스트 대상 (검색으로 이 밖의 종목도 조회 가능)
const WATCHLIST = [
  { code: "005930", name: "삼성전자" },
  { code: "000660", name: "SK하이닉스" },
  { code: "373220", name: "LG에너지솔루션" },
  { code: "207940", name: "삼성바이오로직스" },
  { code: "005380", name: "현대차" },
  { code: "051910", name: "LG화학" },
  { code: "035420", name: "NAVER" },
  { code: "035720", name: "카카오" },
  { code: "005490", name: "POSCO홀딩스" },
  { code: "068270", name: "셀트리온" },
];

// 검색 자동완성용 확장 목록 (워치리스트 + 인기 종목)
const SEARCHABLE = [
  ...WATCHLIST,
  { code: "454910", name: "두산로보틱스" },
  { code: "247540", name: "에코프로비엠" },
  { code: "086520", name: "에코프로" },
  { code: "042660", name: "한화오션" },
  { code: "012450", name: "한화에어로스페이스" },
  { code: "329180", name: "HD현대중공업" },
  { code: "010140", name: "삼성중공업" },
  { code: "196170", name: "알테오젠" },
  { code: "000270", name: "기아" },
  { code: "105560", name: "KB금융" },
  { code: "055550", name: "신한지주" },
  { code: "015760", name: "한국전력" },
  { code: "034020", name: "두산에너빌리티" },
  { code: "010130", name: "고려아연" },
  { code: "011200", name: "HMM" },
  { code: "032830", name: "삼성생명" },
  { code: "018260", name: "삼성에스디에스" },
  { code: "009150", name: "삼성전기" },
  { code: "066570", name: "LG전자" },
  { code: "096770", name: "SK이노베이션" },
];
const NAME_BY_CODE = Object.fromEntries(SEARCHABLE.map((s) => [s.code, s.name]));

/* ── 큰 검색바 (상단 고정) ─────────────────────── */
function SearchBar({ onSelect }) {
  const [q, setQ] = useState("");
  const [focused, setFocused] = useState(false);
  const query = q.trim();
  const matches = query
    ? SEARCHABLE.filter((s) => s.name.includes(query) || s.code.startsWith(query)).slice(0, 8)
    : [];
  const isCode = /^\d{6}$/.test(query);

  const pick = (code) => { onSelect(code); setQ(""); setFocused(false); };

  return (
    <div className="relative">
      <div className="flex items-center gap-2 bg-ink-soft border border-ink-line rounded-xl
                      px-4 py-3 focus-within:border-gold/60 transition">
        <svg className="w-4 h-4 text-muted shrink-0" fill="none" viewBox="0 0 24 24"
             stroke="currentColor" strokeWidth="2">
          <circle cx="11" cy="11" r="7" /><path d="M21 21l-4-4" />
        </svg>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setTimeout(() => setFocused(false), 150)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              if (matches[0]) pick(matches[0].code);
              else if (isCode) pick(query);
            }
          }}
          placeholder="종목 검색 — 이름 또는 6자리 코드 (예: 삼성전자, 두산로보틱스, 005930)"
          className="flex-1 bg-transparent text-sm placeholder:text-muted focus:outline-none"
        />
        {q && (
          <button onClick={() => setQ("")} className="text-muted hover:text-white text-lg leading-none">×</button>
        )}
      </div>

      {focused && (matches.length > 0 || isCode) && (
        <ul className="absolute z-20 mt-1.5 w-full bg-ink-soft border border-ink-line
                       rounded-xl overflow-hidden shadow-2xl">
          {matches.map((s) => (
            <li key={s.code}>
              <button onMouseDown={() => pick(s.code)}
                className="w-full text-left px-4 py-3 text-sm hover:bg-paper flex justify-between">
                <span>{s.name}</span>
                <span className="text-muted font-mono">{s.code}</span>
              </button>
            </li>
          ))}
          {isCode && !matches.some((m) => m.code === query) && (
            <li>
              <button onMouseDown={() => pick(query)}
                className="w-full text-left px-4 py-3 text-sm hover:bg-paper text-gold">
                코드 {query} 직접 조회 →
              </button>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

/* ── 시장 지수 스트립 ──────────────────────────── */
function MarketStrip() {
  const { data, isLoading } = useQuery({
    queryKey: ["indices"], queryFn: endpoints.marketIndices, refetchInterval: 60_000,
  });
  if (isLoading)
    return <div className="h-24 rounded-xl bg-ink-soft border border-ink-line animate-pulse" />;

  // API 응답: { "KOSPI": {price, change_rate}, "KOSDAQ": {...} } (객체)
  const LABELS = { KOSPI: "코스피", KOSDAQ: "코스닥", KOSPI200: "코스피200" };
  const entries = data && typeof data === "object" && !Array.isArray(data)
    ? Object.entries(data)
    : [];

  if (!entries.length)
    return (
      <div className="bg-ink-soft border border-ink-line rounded-xl px-5 py-4 text-sm text-muted">
        지수 정보를 불러오지 못했습니다.
      </div>
    );

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
      {entries.map(([code, idx]) => {
        const cr = idx?.change_rate;            // null일 수 있음
        return (
          <div key={code}
               className="bg-ink-soft border border-ink-line rounded-xl px-5 py-4
                          flex items-center justify-between gap-3">
            <div>
              <div className="text-xs text-muted">{LABELS[code] || code}</div>
              <div className="font-display text-xl font-bold tabular mt-0.5">
                {idx?.price?.toLocaleString("ko-KR", { maximumFractionDigits: 2 }) ?? "—"}
              </div>
              <div className={`text-xs tabular ${cr != null ? signColor(cr) : "text-muted"}`}>
                {cr != null ? `${cr >= 0 ? "▲" : "▼"} ${pct(Math.abs(cr))}` : "전일 대비 —"}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

/* ── 실시간 시세 (토스 거래대금 랭킹) ─────────────── */
function QuoteList({ selected, onSelect }) {
  const { data, isLoading, dataUpdatedAt } = useQuery({
    queryKey: ["ranking", "MARKET_TRADING_AMOUNT"],
    queryFn: () => endpoints.ranking("MARKET_TRADING_AMOUNT", 15),
    refetchInterval: 30_000,
  });
  // 랭킹 응답: [{rank, symbol, price, change_rate, trading_amount}]
  const rows = Array.isArray(data) ? data : [];
  return (
    <Card title="실시간 거래대금 순위" right={
      <span className="text-[11px] text-muted font-mono">
        {dataUpdatedAt ? new Date(dataUpdatedAt).toLocaleTimeString("ko-KR") : ""} · 30초
      </span>
    } className="h-full">
      {isLoading && <div className="text-muted text-sm py-8 text-center">불러오는 중…</div>}
      {!isLoading && !rows.length && (
        <div className="text-muted text-sm py-8 text-center">순위를 불러오지 못했습니다.</div>
      )}
      <ul className="divide-y divide-ink-line/50 -my-2">
        {rows.map((q) => {
          const name = NAME_BY_CODE[q.symbol] || q.name || q.symbol;
          const active = q.symbol === selected;
          return (
            <li key={q.symbol}>
              <button onClick={() => onSelect(q.symbol)}
                className={`w-full flex items-center gap-3 py-3 px-2 rounded-lg text-left
                            transition ${active ? "bg-paper" : "hover:bg-paper/50"}`}>
                <span className="w-5 text-xs text-muted tabular text-right">{q.rank}</span>
                <span className="flex-1 min-w-0">
                  <span className="block text-sm truncate">{name}</span>
                  <span className="block text-[11px] text-muted font-mono">{q.symbol}</span>
                </span>
                <span className="text-right">
                  <span className="block text-sm tabular">{won(q.price)}</span>
                  <span className={`block text-xs tabular ${signColor(q.change_rate)}`}>
                    {pct(q.change_rate)}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

/* ── 차트 패널 ─────────────────────────────────── */
function ChartPanel({ symbol }) {
  const quote = useQuery({
    queryKey: ["quote", symbol], queryFn: () => endpoints.quote(symbol), refetchInterval: 15_000,
  });
  const candles = useQuery({
    queryKey: ["candles", symbol], queryFn: () => endpoints.candles(symbol, 120), staleTime: 60_000,
  });
  const q = quote.data;
  return (
    <Card className="h-full">
      <div className="flex items-baseline gap-4 flex-wrap">
        <div>
          <div className="text-sm text-muted">
            {NAME_BY_CODE[symbol] || q?.name || symbol}
            <span className="font-mono ml-2">{symbol}</span>
            {q?.provider && <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-paper">{q.provider}</span>}
          </div>
          <div className="font-display text-3xl font-bold tabular mt-1">{won(q?.price)}</div>
        </div>
        <div className={`text-lg font-medium tabular ${signColor(q?.change_rate)}`}>
          {pct(q?.change_rate)}<span className="text-xs text-muted ml-1.5">전일 대비</span>
        </div>
      </div>
      <div className="mt-4 border-t border-ink-line pt-4">
        {candles.isLoading && (
          <div className="h-[340px] flex items-center justify-center text-muted text-sm">차트 불러오는 중…</div>
        )}
        {candles.error && (
          <div className="h-[340px] flex items-center justify-center text-up text-sm">
            캔들 조회 실패 — 종목코드를 확인하세요.
          </div>
        )}
        {candles.data && <CandleChart candles={candles.data} />}
      </div>
    </Card>
  );
}

export default function StockPage() {
  const [symbol, setSymbol] = useState("005930");
  return (
    <div className="p-8 max-w-6xl mx-auto">
      <header className="mb-5">
        <h1 className="font-display text-2xl font-bold tracking-tight">시장</h1>
        <p className="text-muted text-sm mt-1">지수 60초 · 시세 30초 · 차트 클릭 즉시</p>
      </header>

      <div className="grid gap-6">
        <SearchBar onSelect={setSymbol} />
        <MarketStrip />
        <div className="grid lg:grid-cols-[minmax(300px,2fr)_3fr] gap-6 items-start">
          <QuoteList selected={symbol} onSelect={setSymbol} />
          <ChartPanel symbol={symbol} />
        </div>
      </div>
    </div>
  );
}
