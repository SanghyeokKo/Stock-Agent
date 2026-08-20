import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { endpoints } from "../api/client.js";
import { Card } from "../components/Card.jsx";
import { won } from "../lib/format.js";
import DecisionDetail from "../components/DecisionDetail.jsx";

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

/* ── HITL 승인 큐 (Step 5) — 승인 대기 주문 1건 ────
   승인 수량을 줄여 일부만 담을 수 있다. 줄인 나머지는 시스템이 따로
   기억하지 않는다 — 다음 사이클이 실제 보유량에서 목표비중 편차를 다시
   계산하므로, 편차가 임계값 이상 남아 있으면 후보로 다시 올라온다.      */
function ApprovalItem({ p, approve, reject }) {
  const [qty, setQty] = useState(p.qty);
  const remain = Math.max(0, Math.floor((new Date(p.expires_at) - Date.now()) / 60000));
  const adjusted = qty !== p.qty;
  const isExit = (p.reasoning || "").startsWith("exit_trigger");
  const busy = approve.isPending && approve.variables?.id === p.id;
  const err = approve.error && approve.variables?.id === p.id;
  const clamp = (v) => Math.max(0, Math.min(p.qty, Math.floor(Number(v) || 0)));

  return (
    <div className="border border-gold/30 bg-gold/5 rounded-lg p-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="tabular text-sm">
          <span className="font-medium">{p.symbol}</span>{" "}
          <span className={p.side === "BUY" ? "text-up" : "text-down"}>{p.side}</span>{" "}
          {p.qty}주 @ {won(p.limit_price)}
          <span className="text-muted ml-2">= {won(p.qty * p.limit_price)}</span>
        </div>
        <span className="text-xs text-muted font-mono">만료까지 ~{remain}분</span>
      </div>
      <div className="text-xs text-muted mt-1.5">{p.reasoning}</div>

      {/* ── 승인 수량 조정 ── */}
      <div className="mt-3 pt-3 border-t border-gold/20">
        <div className="flex items-center justify-between mb-1.5">
          <span className="text-xs text-muted">승인 수량</span>
          {adjusted && (
            <button onClick={() => setQty(p.qty)}
                    className="text-[11px] text-muted hover:text-ink underline">
              전량({p.qty}주)으로 되돌리기
            </button>
          )}
        </div>
        <div className="flex items-center gap-3">
          <input type="range" min="0" max={p.qty} step="1" value={qty}
                 onChange={(e) => setQty(clamp(e.target.value))}
                 className="flex-1 accent-gold" />
          <input type="number" min="0" max={p.qty} value={qty}
                 onChange={(e) => setQty(clamp(e.target.value))}
                 className="w-20 px-2 py-1 rounded bg-paper border border-ink-line
                            text-xs tabular text-right" />
          <span className="text-xs text-muted">주</span>
        </div>
        <div className="text-xs tabular mt-1.5">
          주문 금액 {won(qty * p.limit_price)}
          {adjusted && qty > 0 && (
            <span className="text-muted"> · 제안 {p.qty}주 중 {qty}주</span>
          )}
        </div>

        {qty === 0 && (
          <div className="text-[11px] text-muted mt-1.5">
            0주는 승인이 아닙니다 — 아래 <b>거부</b>를 쓰세요. 사유가 복기 기록에 남습니다.
          </div>
        )}
        {adjusted && qty > 0 && !isExit && (
          <div className="text-[11px] text-muted mt-1.5">
            남는 {p.qty - qty}주는 예약되지 않습니다. 다음 사이클에 목표비중 편차가
            임계값 이상 남아 있으면 후보로 다시 올라옵니다.
          </div>
        )}
        {adjusted && qty > 0 && isExit && (
          <div className="text-[11px] text-down mt-1.5">
            ⚠ 손절·청산 매도를 줄이는 것입니다. 남는 {p.qty - qty}주는 계속 노출된
            상태로 유지되며, 조건이 유지되면 다음 사이클에 다시 매도 후보로 올라옵니다.
          </div>
        )}
      </div>

      {err && (
        <div className="text-xs text-up mt-2">
          ❌ {approve.error.response?.data?.detail || approve.error.message}
        </div>
      )}
      <div className="flex gap-2 mt-3">
        <button onClick={() => approve.mutate({ id: p.id, qty })}
                disabled={approve.isPending || qty < 1}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-gold
                           text-ink hover:brightness-110 disabled:opacity-40">
          {busy ? "실행 중…"
                : adjusted ? `${qty}주만 승인 → 주문 실행` : "승인 → 주문 실행"}
        </button>
        <button onClick={() => {
                  const note = window.prompt("거부 사유 (복기용)", "") ?? "";
                  reject.mutate({ id: p.id, note });
                }}
                className="px-4 py-1.5 rounded-lg text-xs bg-paper hover:bg-ink-line">
          거부
        </button>
      </div>
    </div>
  );
}

function ApprovalQueue() {
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["approvals"], queryFn: endpoints.approvals, refetchInterval: 10_000,
  });
  const done = () => {
    qc.invalidateQueries({ queryKey: ["approvals"] });
    qc.invalidateQueries({ queryKey: ["decisions"] });
  };
  const approve = useMutation({
    mutationFn: ({ id, qty }) => endpoints.approveProposal(id, qty), onSuccess: done,
  });
  const reject = useMutation({
    mutationFn: ({ id, note }) => endpoints.rejectProposal(id, note), onSuccess: done,
  });

  const items = data || [];
  return (
    <Card title={`승인 대기 주문 ${items.length ? `(${items.length})` : ""}`}
          right={<span className="text-[11px] text-muted">30분 내 미결정 = 자동 만료</span>}>
      {!items.length && (
        <div className="text-muted text-sm py-4 text-center">
          대기 중인 주문 제안이 없습니다.
        </div>
      )}
      <div className="space-y-3">
        {items.map((p) => (
          <ApprovalItem key={p.id} p={p} approve={approve} reject={reject} />
        ))}
      </div>
    </Card>
  );
}

/* ── 모드 전환 (Step 5) ────────────────────────── */
function ModeSwitch({ mode }) {
  const qc = useQueryClient();
  const set = useMutation({
    mutationFn: ({ m, confirm }) => endpoints.setMode(m, confirm),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy"] }),
  });
  const MODES = [
    { key: "dry_run", label: "dry_run", desc: "판단만 기록" },
    { key: "approval", label: "approval", desc: "사람 승인 후 주문" },
    { key: "auto", label: "auto", desc: "자동 주문" },
  ];
  return (
    <div className="flex items-center gap-2 flex-wrap">
      {MODES.map((m) => (
        <button key={m.key}
          onClick={() => {
            if (m.key === mode) return;
            if (m.key === "auto") {
              const ok = window.prompt(
                "auto 승격은 조건표(거부율<30%, 4주 운영 등) 충족 후에만.\n" +
                "진행하려면 PROMOTE 를 입력하세요.");
              if (ok !== "PROMOTE") return;
              set.mutate({ m: m.key, confirm: "PROMOTE" });
            } else {
              set.mutate({ m: m.key, confirm: "" });
            }
          }}
          className={`px-3 py-1.5 rounded-lg text-xs font-mono border transition ${
            mode === m.key
              ? "border-gold text-gold bg-gold/10"
              : "border-ink-line text-muted hover:text-white"}`}
          title={m.desc}>
          {m.label}
        </button>
      ))}
      {set.error && (
        <span className="text-xs text-up">
          {set.error.response?.data?.detail || set.error.message}
        </span>
      )}
    </div>
  );
}

const FILL_STATUS = {
  submitted: ["접수", "text-muted"],
  filled: ["체결완료", "text-down"],
  partial: ["부분체결", "text-gold"],
  simulated: ["모의체결", "text-muted"],
  canceled: ["취소", "text-muted"],
  expired_canceled: ["미체결취소", "text-up"],
  error: ["주문거부", "text-up"],
  // 접수 여부/체결 여부를 확정하지 못한 주문 — 사람이 계좌를 직접 봐야 한다
  unconfirmed: ["확인필요", "text-gold"],
};

function TradeHistory() {
  const qc = useQueryClient();
  const trades = useQuery({
    queryKey: ["trades"], queryFn: () => endpoints.trades(20), refetchInterval: 30_000,
  });
  const reconcile = useMutation({
    mutationFn: endpoints.reconcile,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["trades"] });
      qc.invalidateQueries({ queryKey: ["holdings"] });
    },
  });
  const rows = trades.data || [];
  return (
    <Card title="주문 · 체결 내역" right={
      <button onClick={() => reconcile.mutate()} disabled={reconcile.isPending}
        className="px-3 py-1.5 rounded-lg text-xs bg-paper hover:bg-ink-line disabled:opacity-40">
        {reconcile.isPending ? "정산 중…" : "체결 정산"}
      </button>
    }>
      {reconcile.data && (
        <div className="mb-3 text-xs text-muted">
          정산 결과 — 체결 {reconcile.data.filled} · 부분 {reconcile.data.partial} ·
          취소 {reconcile.data.canceled} · 미체결 {reconcile.data.still_open}
          {reconcile.data.unconfirmed > 0 && (
            <span className="text-gold"> · 확인필요 {reconcile.data.unconfirmed}</span>
          )}
          {reconcile.data.errors?.length > 0 && (
            <div className="text-up mt-1 space-y-0.5">
              {reconcile.data.errors.map((e, i) => <div key={i}>· {e}</div>)}
            </div>
          )}
        </div>
      )}
      {!rows.length && <div className="text-muted text-sm py-4 text-center">주문 내역이 없습니다.</div>}
      <div className="space-y-2">
        {rows.map((t) => {
          const [label, cls] = FILL_STATUS[t.status] || [t.status, "text-muted"];
          return (
            <div key={t.id} className="flex items-center justify-between text-sm border-b border-ink-line/40 pb-2">
              <span className="tabular">
                {t.symbol} <span className={t.side === "BUY" ? "text-up" : "text-down"}>{t.side}</span>
                {" "}{t.filled_qty > 0 && t.filled_qty < t.qty
                  ? `${t.filled_qty}/${t.qty}` : t.qty}주
                {(t.filled_price || t.limit_price) && (
                  <span className="text-muted ml-1">
                    @ {won(t.filled_price || t.limit_price)}
                    {!t.filled_price && t.limit_price && (
                      <span className="text-[10px] ml-0.5">(주문가)</span>
                    )}
                  </span>
                )}
                {t.filled_price && t.qty && (
                  <span className="text-muted ml-1.5 text-xs">
                    = {won((t.filled_price) * (t.filled_qty || t.qty))}
                  </span>
                )}
              </span>
              <span className="flex items-center gap-2">
                <span className={`text-xs ${cls}`}>{label}</span>
                <span className="text-[10px] text-muted font-mono">
                  {new Date(t.created_at).toLocaleTimeString("ko-KR")}
                </span>
              </span>
            </div>
          );
        })}
      </div>
    </Card>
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

function OutcomeRow({ o }) {
  const cell = (v) =>
    v == null ? <span className="text-muted">—</span>
      : <span className={v > 0 ? "text-up" : v < 0 ? "text-down" : "text-muted"}>
          {v > 0 ? "+" : ""}{v}%
        </span>;
  return (
    <div className="grid grid-cols-[1fr_auto_auto_auto] gap-x-4 text-xs tabular py-1">
      <span>{o.symbol} <span className={o.side === "BUY" ? "text-up" : "text-down"}>{o.side}</span></span>
      <span>1d {cell(o.pnl_1d)}</span>
      <span>5d {cell(o.pnl_5d)}</span>
      <span>20d {cell(o.pnl_20d)}</span>
    </div>
  );
}

function ReviewBox({ d }) {
  const qc = useQueryClient();
  const [note, setNote] = useState(d.review_note || "");
  const save = useMutation({
    mutationFn: () => endpoints.saveReview(d.id, note),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["decisions"] }),
  });
  return (
    <div className="mt-3 pt-3 border-t border-ink-line/60">
      <div className="text-xs text-muted mb-1.5">
        복기 메모 {d.review_note ? "✅" : (d.virtual_fills?.length ? "⚠️ 미작성" : "")}
      </div>
      <div className="flex gap-2 items-start">
        <textarea value={note} onChange={(e) => setNote(e.target.value)}
          rows={note ? Math.min(14, note.split("\n").length + 1) : 6}
          placeholder={"[판단] 승인 / 거부 / 해당없음\n[상황] \n[평가] \n[★발견] \n[의문] \n[결과] (3~5일 뒤 기입)"}
          className="flex-1 bg-ink border border-ink-line rounded px-3 py-2 text-xs
                     leading-relaxed font-mono whitespace-pre-wrap resize-y
                     placeholder:text-muted/70 focus:outline-none focus:border-gold/50" />
        <button onClick={() => save.mutate()} disabled={save.isPending}
          className="px-3 py-1.5 rounded text-xs bg-paper hover:bg-ink-line
                     disabled:opacity-40 transition shrink-0">
          {save.isPending ? "저장중" : "저장"}
        </button>
      </div>
    </div>
  );
}

function DecisionCard({ d }) {
  const fills = d.virtual_fills || [];
  const checks = d.risk_checks || [];
  const llmStocks = d.llm?.stocks || [];
  return (
    <div className="border border-ink-line rounded-lg p-4">
      <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
        <span className={`text-xs font-mono px-2 py-1 rounded border ${actionStyle(d.final_action)}`}>
          {d.final_action}
        </span>
        <span className="text-xs text-muted font-mono">
          v{d.strategy_version} · {d.llm?.model && d.llm.model !== "stub" && (
            <span className="text-gold">LLM:{d.llm.model} · </span>
          )}
          {new Date(d.created_at).toLocaleString("ko-KR")}
        </span>
      </div>

      {llmStocks.length > 0 && (
        <div className="mb-3 flex flex-wrap gap-1.5">
          {llmStocks.map((st) => (
            <span key={st.symbol}
              className={`text-[10px] font-mono px-2 py-1 rounded border ${
                st.gate_passed ? "border-down/40 text-down" : "border-up/40 text-up"}`}>
              {st.symbol} 감성{st.sentiment >= 0 ? "+" : ""}{st.sentiment} · 확신{st.confidence}
              {!st.gate_passed && " · 게이트탈락"}
            </span>
          ))}
        </div>
      )}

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

      {(d.outcomes || []).length > 0 && (
        <div className="mb-3">
          <div className="text-xs text-muted mb-1">사후 성과 (가상)</div>
          {d.outcomes.map((o, i) => <OutcomeRow key={i} o={o} />)}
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
      <DecisionDetail d={d} />

      <ReviewBox d={d} />
    </div>
  );
}

export default function TradingPage() {
  const strategy = useQuery({ queryKey: ["strategy"], queryFn: endpoints.strategy });
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => endpoints.rules("active") });
  const decisions = useQuery({ queryKey: ["decisions"], queryFn: () => endpoints.decisions(10) });
  const health = useQuery({ queryKey: ["ruleHealth"], queryFn: endpoints.ruleHealth });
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
        <Card title="데몬 제어" right={<ModeSwitch mode={s?.mode} />}>
          <DaemonControls />
        </Card>

        <ApprovalQueue />

        <TradeHistory />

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

          <Card title={`활성 규칙 (${rules.data?.length ?? 0})`} right={
            health.data?.dormant?.length ? (
              <span className="text-[10px] text-up">⚠ 휴면 {health.data.dormant.length}</span>
            ) : null
          }>
            <ul className="space-y-2 text-sm">
              {(rules.data || []).map((r) => {
                const isDormant = (health.data?.dormant || []).includes(r.name);
                return (
                  <li key={r.rule_id} className="flex items-center justify-between gap-2">
                    <span className={isDormant ? "text-muted" : ""}>
                      {r.name}
                      {isDormant && (
                        <span className="ml-1.5 text-[10px] text-up" title="지표 값이 없어 발동하지 않습니다">
                          ⚠ 휴면
                        </span>
                      )}
                    </span>
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-paper text-muted shrink-0">
                      {r.rule_type}
                    </span>
                  </li>
                );
              })}
              {!rules.data?.length && <li className="text-muted">활성 규칙 없음</li>}
            </ul>
            {health.data?.dormant?.length > 0 && (
              <div className="mt-3 pt-3 border-t border-ink-line text-[11px] text-up">
                ⚠ 휴면 규칙은 필요한 지표 값을 구하지 못해 <b>실제로 발동하지 않습니다.</b>
                {Object.values(health.data.detail || {})
                  .filter((d) => !d.available)
                  .map((d, i) => (
                    <div key={i} className="text-muted mt-1">
                      · {d.name}: {d.dormant_reason}
                    </div>
                  ))}
              </div>
            )}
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
