import { useQuery } from "@tanstack/react-query";
import { PieChart, Pie, Cell, ResponsiveContainer } from "recharts";
import { endpoints } from "../api/client.js";
import { Card } from "../components/Card.jsx";
import { won, pct, signColor } from "../lib/format.js";

const DONUT = ["#c9a35b", "#3d7de0", "#e0483d", "#5b9d7a", "#9d5bc9", "#c98f5b"];

function AssetHero({ summary }) {
  const total = summary?.total_asset;
  const stock = summary?.stock_value ?? 0;
  const cash = summary?.cash ?? 0;
  const unrealized = summary?.unrealized_pnl ?? 0;
  const unrealizedPct = summary?.unrealized_pnl_pct ?? 0;
  const realized = summary?.realized_pnl ?? 0;
  const totalPnl = summary?.total_pnl ?? 0;
  const stockPct = total ? (stock / total) * 100 : 0;
  const clr = (v) => (v > 0 ? "text-up" : v < 0 ? "text-down" : "text-muted");
  const sg = (v) => (v > 0 ? "+" : "");
  return (
    <div className="bg-gradient-to-br from-paper to-ink-soft border border-ink-line rounded-xl p-6">
      <div className="text-[13px] text-muted uppercase tracking-wide">총 평가자산</div>
      <div className="mt-2 flex items-end gap-3 flex-wrap">
        <span className="font-display text-4xl font-bold tabular tracking-tight">
          {won(total)}
        </span>
        {/* 총손익 = 미실현 + 실현 */}
        <span className={`text-lg font-medium tabular pb-1 ${clr(totalPnl)}`}>
          {sg(totalPnl)}{won(totalPnl)}
          <span className="text-xs text-muted ml-1.5">총손익</span>
        </span>
      </div>
      {/* 미실현 / 실현 분해 */}
      <div className="mt-2 flex gap-4 text-xs">
        <span className="text-muted">
          평가손익(보유){" "}
          <span className={clr(unrealized) + " tabular"}>
            {sg(unrealized)}{won(unrealized)} ({sg(unrealized)}{unrealizedPct}%)
          </span>
        </span>
        <span className="text-muted">
          실현손익(매도){" "}
          <span className={clr(realized) + " tabular"}>
            {sg(realized)}{won(realized)}
          </span>
        </span>
      </div>
      <div className="mt-4 flex gap-6 text-sm">
        <div>
          <span className="text-muted">주식 </span>
          <span className="tabular">{won(stock)}</span>
          <span className="text-muted tabular"> ({stockPct.toFixed(1)}%)</span>
        </div>
        <div>
          <span className="text-muted">현금 </span>
          <span className="tabular">{won(cash)}</span>
        </div>
      </div>
      {/* 주식/현금 비율 바 */}
      <div className="mt-4 h-2 rounded-full overflow-hidden bg-ink-line flex">
        <div className="bg-gold h-full" style={{ width: `${stockPct}%` }} />
        <div className="bg-down/40 h-full" style={{ width: `${100 - stockPct}%` }} />
      </div>
    </div>
  );
}

function AllocationDonut({ weights }) {
  const data = (weights || []).filter((w) => w.weight_pct > 0);
  if (!data.length)
    return <div className="text-muted text-sm py-8 text-center">보유 종목이 없습니다.</div>;
  return (
    <div className="flex items-center gap-6">
      <div className="w-40 h-40 shrink-0">
        <ResponsiveContainer>
          <PieChart>
            <Pie data={data} dataKey="weight_pct" nameKey="name"
                 innerRadius={45} outerRadius={70} paddingAngle={2} stroke="none">
              {data.map((_, i) => <Cell key={i} fill={DONUT[i % DONUT.length]} />)}
            </Pie>
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="flex-1 space-y-2">
        {data.map((w, i) => (
          <li key={w.symbol} className="flex items-center justify-between text-sm">
            <span className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: DONUT[i % DONUT.length] }} />
              {w.name || w.symbol}
            </span>
            <span className="tabular text-muted">{w.weight_pct.toFixed(1)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function HoldingsTable({ holdings }) {
  if (!holdings?.length)
    return <div className="text-muted text-sm py-6 text-center">보유 종목이 없습니다.</div>;
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="text-muted text-xs uppercase tracking-wide border-b border-ink-line">
          <th className="text-left font-medium pb-2.5">종목</th>
          <th className="text-right font-medium pb-2.5">수량</th>
          <th className="text-right font-medium pb-2.5">평단</th>
          <th className="text-right font-medium pb-2.5">현재가</th>
          <th className="text-right font-medium pb-2.5">평가손익</th>
        </tr>
      </thead>
      <tbody>
        {holdings.map((h) => (
          <tr key={h.symbol} className="border-b border-ink-line/50 last:border-0">
            <td className="py-3">
              <div>{h.name}</div>
              <div className="text-xs text-muted font-mono">{h.symbol}</div>
            </td>
            <td className="text-right tabular">{h.quantity}</td>
            <td className="text-right tabular text-muted">{won(h.avg_price)}</td>
            <td className="text-right tabular">{won(h.current_price)}</td>
            <td className={`text-right tabular font-medium ${signColor(h.pnl_rate)}`}>
              {pct(h.pnl_rate)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function DashboardPage() {
  const summary = useQuery({ queryKey: ["summary"], queryFn: endpoints.portfolioSummary });
  const holdings = useQuery({ queryKey: ["holdings"], queryFn: endpoints.holdings });

  const err = summary.error || holdings.error;

  return (
    <div className="p-8 max-w-5xl mx-auto">
      <header className="mb-6">
        <h1 className="font-display text-2xl font-bold tracking-tight">포트폴리오</h1>
        <p className="text-muted text-sm mt-1">한국투자증권 모의투자 계좌 · 15초마다 자동 갱신</p>
      </header>

      {err && (
        <div className="mb-6 rounded-lg border border-up/40 bg-up/10 px-4 py-3 text-sm text-up">
          백엔드에 연결하지 못했습니다. 서버(python server.py)가 실행 중인지 확인하세요.
        </div>
      )}

      <div className="grid gap-6">
        <AssetHero summary={summary.data} />
        <div className="grid md:grid-cols-2 gap-6">
          <Card title="자산 구성">
            <AllocationDonut weights={summary.data?.weights} />
          </Card>
          <Card title="계좌 요약">
            <dl className="space-y-3 text-sm">
              <div className="flex justify-between">
                <dt className="text-muted">보유 종목 수</dt>
                <dd className="tabular">{summary.data?.holdings_count ?? "—"}개</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted">주식 평가액</dt>
                <dd className="tabular">{won(summary.data?.stock_value)}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted">예수금</dt>
                <dd className="tabular">{won(summary.data?.cash)}</dd>
              </div>
            </dl>
          </Card>
        </div>
        <Card title="보유 종목">
          <HoldingsTable holdings={holdings.data} />
        </Card>
      </div>
    </div>
  );
}
