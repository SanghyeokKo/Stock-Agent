import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { endpoints } from "../api/client.js";
import { Card } from "../components/Card.jsx";
import { won } from "../lib/format.js";

function DaemonControls() {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["daemon"], queryFn: endpoints.daemonStatus });
  const invalidate = () => qc.invalidateQueries({ queryKey: ["daemon"] });
  const run = useMutation({ mutationFn: endpoints.runCycle,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["decisions"] }) });
  const start = useMutation({ mutationFn: endpoints.daemonStart, onSuccess: invalidate });
  const pause = useMutation({ mutationFn: endpoints.daemonPause, onSuccess: invalidate });
  const kill = useMutation({ mutationFn: endpoints.daemonKill, onSuccess: invalidate });

  const running = status.data?.running;
  const btn = "px-3.5 py-2 rounded-lg text-sm font-medium transition disabled:opacity-40";

  return (
    <div className="flex flex-wrap items-center gap-2.5">
      <button className={`${btn} bg-gold text-ink hover:brightness-110`}
              onClick={() => run.mutate()} disabled={run.isPending}>
        {run.isPending ? "실행 중…" : "사이클 1회 실행"}
      </button>
      <button className={`${btn} bg-paper hover:bg-ink-line`}
              onClick={() => start.mutate()} disabled={running}>데몬 시작</button>
      <button className={`${btn} bg-paper hover:bg-ink-line`}
              onClick={() => pause.mutate()} disabled={!running}>일시정지</button>
      <button className={`${btn} bg-up/20 text-up hover:bg-up/30`}
              onClick={() => kill.mutate()}>긴급 정지</button>
      {run.data && (
        <span className="text-xs text-muted font-mono ml-1">
          → {run.data.final_action} (후보 {run.data.candidates ?? 0} / 승인 {run.data.approved_virtual ?? 0})
        </span>
      )}
    </div>
  );
}

const ACTION_STYLE = {
  all_rejected_by_risk: "text-up border-up/40 bg-up/10",
  no_action: "text-muted border-ink-line bg-ink-soft",
  aborted_collect_failed: "text-up border-up/40 bg-up/10",
};
function actionStyle(a) {
  if (a?.startsWith("vetoed")) return "text-gold border-gold/40 bg-gold/10";
  if (a?.endsWith("_recorded")) return "text-down border-down/40 bg-down/10";
  return ACTION_STYLE[a] || "text-muted border-ink-line bg-ink-soft";
}

function DecisionCard({ d }) {
  const fills = d.virtual_fills || [];
  const checks = d.risk_checks || [];
  return (
    <div className="border border-ink-line rounded-lg p-4">
      <div className="flex items-center justify-between mb-3">
        <span className={`text-xs font-mono px-2 py-1 rounded border ${actionStyle(d.final_action)}`}>
          {d.final_action}
        </span>
        <span className="text-xs text-muted font-mono">
          v{d.strategy_version} · {new Date(d.created_at).toLocaleString("ko-KR")}
        </span>
      </div>

      {fills.length > 0 && (
        <div className="mb-3">
          <div className="text-xs text-muted mb-1.5">가상 체결</div>
          <div className="space-y-1">
            {fills.map((f, i) => (
              <div key={i} className="flex justify-between text-sm tabular">
                <span>{f.symbol} <span className={f.side === "BUY" ? "text-up" : "text-down"}>{f.side}</span></span>
                <span>{f.qty}주 @ {won(f.virtual_price)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {checks.length > 0 && (
        <details className="text-xs">
          <summary className="text-muted cursor-pointer hover:text-white">
            리스크 검증 상세 ({checks.length}건)
          </summary>
          <div className="mt-2 space-y-2">
            {checks.map((c, i) => (
              <div key={i} className="border border-ink-line/60 rounded p-2">
                <div className="flex justify-between tabular">
                  <span>{c.symbol} {c.side} {c.qty}주 @ {won(c.limit_price)}</span>
                  <span className={c.passed ? "text-down" : "text-up"}>
                    {c.passed ? "통과" : "거부"}
                  </span>
                </div>
                <div className="text-muted mt-1">{c.reason}</div>
                {c.checks && (
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {Object.entries(c.checks).map(([k, v]) => (
                      <span key={k}
                        className={`px-1.5 py-0.5 rounded font-mono text-[10px] ${
                          v ? "bg-down/15 text-down" : "bg-up/20 text-up"}`}>
                        {k}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

export default function TradingPage() {
  const strategy = useQuery({ queryKey: ["strategy"], queryFn: endpoints.strategy });
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => endpoints.rules("active") });
  const decisions = useQuery({ queryKey: ["decisions"], queryFn: () => endpoints.decisions(10) });
  const s = strategy.data;

  return (
    <div className="p-8 max-w-5xl mx-auto">
      <header className="mb-6">
        <h1 className="font-display text-2xl font-bold tracking-tight">전략 · 판단로그</h1>
        <p className="text-muted text-sm mt-1">
          모드 <span className="text-gold font-mono">{s?.mode ?? "—"}</span> · 전략 v{s?.version ?? "—"}
        </p>
      </header>

      <div className="grid gap-6">
        <Card title="데몬 제어">
          <DaemonControls />
        </Card>

        <div className="grid md:grid-cols-2 gap-6">
          <Card title="목표 비중">
            {s?.targets ? (
              <ul className="space-y-2 text-sm">
                {Object.entries(s.targets).map(([sym, w]) => (
                  <li key={sym} className="flex justify-between">
                    <span className="font-mono">{sym}</span>
                    <span className="tabular">{w}%</span>
                  </li>
                ))}
                <li className="flex justify-between text-muted pt-2 border-t border-ink-line">
                  <span>현금 (암묵)</span>
                  <span className="tabular">
                    {100 - Object.values(s.targets).reduce((a, b) => a + b, 0)}%
                  </span>
                </li>
              </ul>
            ) : <div className="text-muted text-sm">—</div>}
          </Card>

          <Card title={`활성 규칙 (${rules.data?.length ?? 0})`}>
            <ul className="space-y-2 text-sm">
              {(rules.data || []).map((r) => (
                <li key={r.rule_id} className="flex items-center justify-between">
                  <span>{r.name}</span>
                  <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-paper text-muted">
                    {r.rule_type}
                  </span>
                </li>
              ))}
              {!rules.data?.length && <li className="text-muted">활성 규칙 없음</li>}
            </ul>
          </Card>
        </div>

        <Card title="판단 로그" right={
          <span className="text-xs text-muted">최근 10건</span>
        }>
          <div className="space-y-3">
            {(decisions.data || []).map((d) => <DecisionCard key={d.id} d={d} />)}
            {!decisions.data?.length && (
              <div className="text-muted text-sm text-center py-6">
                아직 판단 기록이 없습니다. "사이클 1회 실행"을 눌러보세요.
              </div>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
