import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { endpoints } from "../api/client.js";
import { Card } from "../components/Card.jsx";
import CandleChart from "../components/CandleChart.jsx";
import { won, pct, signColor } from "../lib/format.js";

/* ── 활성 규칙 한 줄 (삭제 버튼 포함) ──────────── */
function RuleRow({ rule }) {
  const qc = useQueryClient();
  const retire = useMutation({
    mutationFn: () => endpoints.retireRule(rule.rule_id, "사용자 삭제"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["rules"] });
      qc.invalidateQueries({ queryKey: ["strategy"] });
    },
  });
  return (
    <li className="flex items-center justify-between text-sm group">
      <span className="flex items-center gap-2">
        <span className="h-1.5 w-1.5 rounded-full bg-down" />
        {rule.name}
      </span>
      <span className="flex items-center gap-2">
        <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-paper text-muted">
          {rule.rule_type}
        </span>
        <button
          onClick={() => {
            if (window.confirm(`'${rule.name}' 규칙을 삭제(은퇴)할까요?`)) retire.mutate();
          }}
          disabled={retire.isPending}
          className="text-muted hover:text-up text-xs opacity-0 group-hover:opacity-100
                     transition disabled:opacity-40"
          title="규칙 삭제">
          ✕
        </button>
      </span>
    </li>
  );
}

/* ── 현재 전략 상태 (활성 규칙 + 목표비중) ─────── */
function StrategyStatus() {
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => endpoints.rules("active") });
  const strategy = useQuery({ queryKey: ["strategy"], queryFn: endpoints.strategy });
  const s = strategy.data;
  const list = rules.data || [];
  return (
    <Card title="현재 전략 상태" right={
      <span className="text-[11px] text-muted font-mono">v{s?.version ?? "—"} · {s?.mode ?? "—"}</span>
    }>
      <div className="text-xs text-muted mb-1.5">목표 비중</div>
      <div className="flex flex-wrap gap-1.5 mb-4">
        {s?.targets && Object.entries(s.targets).map(([sym, w]) => (
          <span key={sym} className="px-2 py-1 rounded bg-paper font-mono tabular text-xs">
            {sym} {w}%
          </span>
        ))}
        <span className="px-2 py-1 rounded bg-ink text-muted font-mono tabular text-xs">
          현금 {s?.targets ? 100 - Object.values(s.targets).reduce((a, b) => a + b, 0) : "—"}%
        </span>
      </div>
      <div className="text-xs text-muted mb-1.5">활성 규칙 ({list.length}/10)</div>
      <ul className="space-y-1.5">
        {list.map((r) => (
          <RuleRow key={r.rule_id} rule={r} />
        ))}
        {!list.length && <li className="text-muted text-sm">활성 규칙 없음</li>}
      </ul>
    </Card>
  );
}

/* ── 편입 후보 종목 차트 (제안 카드 안에서 사용) ── */
function PickChart({ symbol, name }) {
  const quote = useQuery({
    queryKey: ["quote", symbol], queryFn: () => endpoints.quote(symbol),
  });
  const candles = useQuery({
    queryKey: ["candles", symbol], queryFn: () => endpoints.candles(symbol, 60),
    staleTime: 60_000,
  });
  const q = quote.data;
  return (
    <div className="border border-ink-line rounded-lg p-3 bg-ink">
      <div className="flex items-baseline justify-between mb-2">
        <span className="text-sm">{name} <span className="font-mono text-muted">{symbol}</span></span>
        {q && (
          <span className="text-sm tabular">
            {won(q.price)} <span className={signColor(q.change_rate)}>{pct(q.change_rate)}</span>
          </span>
        )}
      </div>
      <div className="h-[180px] overflow-hidden relative">
        {candles.isLoading && <div className="h-full flex items-center justify-center text-muted text-xs">차트 로딩…</div>}
        {candles.error && <div className="h-full flex items-center justify-center text-up text-xs">차트 조회 실패</div>}
        {candles.data && <CandleChart candles={candles.data} height={180} />}
      </div>
    </div>
  );
}

/* ── 전략 제안 카드 (발굴/학습 공통) ───────────── */
function ProposalCard({ p }) {
  const qc = useQueryClient();
  // 종목 편입 제안이면 각 종목 비중을 편집 가능하게 초기화
  const initialWeights = {};
  if (p.kind === "target_change") {
    (p.payload?.picks || []).forEach((pick) => {
      initialWeights[pick.symbol] = pick.proposed_weight_pct;
    });
  }
  const [weights, setWeights] = useState(initialWeights);

  const done = () => {
    qc.invalidateQueries({ queryKey: ["proposals"] });
    qc.invalidateQueries({ queryKey: ["strategy"] });
    qc.invalidateQueries({ queryKey: ["rules"] });
  };
  const approve = useMutation({
    mutationFn: () =>
      endpoints.approveProposalStrategy(
        p.id, "",
        p.kind === "target_change" ? weights : null
      ),
    onSuccess: done,
  });
  const [refineText, setRefineText] = useState("");
  const refine = useMutation({
    mutationFn: () => endpoints.refineProposal(p.id, refineText),
    onSuccess: () => { setRefineText(""); done(); },
  });
  const reject = useMutation({
    mutationFn: (note) => endpoints.rejectProposalStrategy(p.id, note), onSuccess: done,
  });

  const rag = p.rag_verification || {};
  const ragBadge = { agree: ["✓ 자료와 부합", "text-down border-down/40"],
                     conflict: ["⚠ 자료와 상충", "text-up border-up/40"],
                     not_found: ["? 자료에서 미확인", "text-muted border-ink-line"],
                     unknown: ["? 자료에서 미확인", "text-muted border-ink-line"] }[rag.status];

  return (
    <div className="border border-gold/30 bg-gold/5 rounded-lg p-4">
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-paper text-muted mr-2">
            {p.kind === "target_change" ? "종목 편입" : "규칙 추가"}
          </span>
          <span className="text-sm font-medium">{p.title}</span>
        </div>
        <span className="text-[11px] text-muted font-mono">
          {p.source === "chat" ? "대화 학습" : "AI 발굴"}
        </span>
      </div>

      {p.user_statement && (
        <div className="mt-2 text-xs text-muted italic border-l-2 border-ink-line pl-2">
          "{p.user_statement}"
        </div>
      )}

      <div className="mt-3 space-y-2 text-xs">
        <div>
          <span className="text-muted">근거 </span>
          <span className="whitespace-pre-line">{p.rationale}</span>
        </div>
        <div>
          <span className="text-muted">반대 근거 </span>
          <span className="whitespace-pre-line">{p.counter_evidence}</span>
        </div>
        {ragBadge && (
          <div className={`inline-block px-2 py-1 rounded border ${ragBadge[1]}`}>
            📚 {ragBadge[0]}
            {rag.note && <span className="text-muted ml-1.5">— {rag.note}</span>}
          </div>
        )}
        {p.evidence?.llm_feedback?.comment && (
          <div className={`px-2 py-1.5 rounded border ${
            p.evidence.llm_feedback.practicality === "impractical" ? "border-up/40 text-up"
              : p.evidence.llm_feedback.practicality === "caution" ? "border-gold/40 text-gold"
              : "border-down/40 text-down"}`}>
            🤖 {p.evidence.llm_feedback.comment}
          </div>
        )}
      </div>

      {/* 영향 미리보기 */}
      {p.impact_preview && Object.keys(p.impact_preview).length > 0 && (
        <div className="mt-3 bg-ink border border-ink-line rounded p-3 text-xs">
          <div className="text-muted mb-1.5">📊 승인 시 영향</div>
          {p.kind === "target_change" ? (
            <>
              <div className="tabular">
                주식 비중 합계 {p.impact_preview.total_stock_pct}% ·
                현금 {p.impact_preview.cash_pct_after}%
              </div>
              {p.impact_preview.after && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {Object.entries(p.impact_preview.after).map(([sym, w]) => {
                    const isNew = !(p.impact_preview.before || {})[sym];
                    return (
                      <span key={sym}
                        className={`px-1.5 py-0.5 rounded font-mono tabular ${
                          isNew ? "bg-gold/20 text-gold" : "bg-paper text-muted"}`}>
                        {sym} {w}%{isNew && " NEW"}
                      </span>
                    );
                  })}
                </div>
              )}
              {p.impact_preview.warning && (
                <div className="text-up mt-1.5">⚠ {p.impact_preview.warning}</div>
              )}
            </>
          ) : (
            <div className={p.impact_preview.no_data ? "text-muted" : ""}>
              {p.impact_preview.summary}
            </div>
          )}
        </div>
      )}

      {/* 종목 편입 제안이면 비중 조정 + 후보 종목 차트 */}
      {p.kind === "target_change" && p.payload?.picks?.length > 0 && (
        <div className="mt-3 grid gap-3">
          {p.payload.picks.map((pick) => {
            const nm = (p.evidence?.candidates || []).find(
              (c) => c.symbol === pick.symbol)?.name || pick.symbol;
            const w = weights[pick.symbol] ?? pick.proposed_weight_pct;
            return (
              <div key={pick.symbol}>
                <div className="flex items-center gap-3 mb-1.5">
                  <span className="text-sm flex-1">{nm} <span className="font-mono text-muted">{pick.symbol}</span></span>
                  <input type="range" min="0" max="30" step="0.5" value={w}
                    onChange={(e) => setWeights({ ...weights, [pick.symbol]: parseFloat(e.target.value) })}
                    className="w-32 accent-gold" />
                  <div className="flex items-center gap-1">
                    <input type="number" min="0" max="30" step="0.5" value={w}
                      onChange={(e) => setWeights({ ...weights, [pick.symbol]: parseFloat(e.target.value) || 0 })}
                      className="w-14 bg-paper border border-ink-line rounded px-1.5 py-0.5 text-xs tabular text-right" />
                    <span className="text-xs text-muted">%</span>
                  </div>
                </div>
                {w <= 0 && <div className="text-[11px] text-up mb-1">비중 0% — 이 종목은 편입에서 제외됩니다</div>}
                <PickChart symbol={pick.symbol} name={nm} />
              </div>
            );
          })}
          <div className="text-xs text-muted">
            조정 후 주식 비중 합계 ~{
              (Object.entries(weights).reduce((a, [, v]) => a + v, 0) +
               Object.entries(p.impact_preview?.before || {}).reduce((a, [, v]) => a + v, 0)).toFixed(1)
            }%
          </div>
        </div>
      )}

      {p.conflicts?.length > 0 && (
        <div className="mt-2 text-xs text-up">
          ⚠ 기존 전략과 상충: {p.conflicts.join(" / ")}
        </div>
      )}

      {approve.error && (
        <div className="mt-2 text-xs text-up">
          ❌ {approve.error.response?.data?.detail || approve.error.message}
        </div>
      )}

      {/* 규칙 제안은 대화로 수정 가능 */}
      {p.kind === "rule_add" && (
        <div className="mt-3 pt-3 border-t border-ink-line/60">
          <div className="text-[11px] text-muted mb-1.5">💬 이 규칙을 더 다듬고 싶으면</div>
          <div className="flex gap-2">
            <input value={refineText} onChange={(e) => setRefineText(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && refineText.trim() && refine.mutate()}
              placeholder="예: 이격도 5 이상으로 바꿔줘 / 전량 매도로 / 조건 더 엄격하게"
              className="flex-1 bg-ink border border-ink-line rounded px-3 py-1.5 text-xs
                         placeholder:text-muted focus:outline-none focus:border-gold/50" />
            <button onClick={() => refine.mutate()} disabled={!refineText.trim() || refine.isPending}
              className="px-3 py-1.5 rounded text-xs bg-paper hover:bg-ink-line disabled:opacity-40">
              {refine.isPending ? "수정 중…" : "수정 요청"}
            </button>
          </div>
          {refine.data && !refine.data.ok && (
            <div className="text-[11px] text-up mt-1.5">{refine.data.error || refine.data.message}</div>
          )}
          {refine.isError && (
            <div className="text-[11px] text-up mt-1.5">
              {refine.error?.response?.data?.detail || refine.error?.message}
            </div>
          )}
        </div>
      )}

      <div className="flex gap-2 mt-3">
        <button onClick={() => approve.mutate()} disabled={approve.isPending}
          className="px-4 py-1.5 rounded-lg text-xs font-medium bg-gold text-ink
                     hover:brightness-110 disabled:opacity-40">
          {approve.isPending ? "적용 중…" : "승인 → 전략 반영"}
        </button>
        <button onClick={() => reject.mutate(window.prompt("거부 사유", "") ?? "")}
          className="px-4 py-1.5 rounded-lg text-xs bg-paper hover:bg-ink-line">
          거부
        </button>
      </div>
    </div>
  );
}

/* ── 종목 발굴 패널 ────────────────────────────── */
function DiscoveryPanel() {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => endpoints.discover("KOSPI"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["proposals"] }),
  });
  const r = run.data;
  return (
    <Card title="AI 종목 발굴" right={
      <button onClick={() => run.mutate()} disabled={run.isPending}
        className="px-3 py-1.5 rounded-lg text-xs font-medium bg-gold text-ink
                   hover:brightness-110 disabled:opacity-40">
        {run.isPending ? "분석 중… (1~2분)" : "발굴 실행"}
      </button>
    }>
      <p className="text-xs text-muted">
        정량 스크리닝(가격·등락률 필터)으로 후보를 압축한 뒤, LLM이 뉴스를 분석해
        편입 후보를 선별합니다. 결과는 <span className="text-gold">제안</span>으로만 남고,
        승인해야 목표 비중에 반영됩니다.
      </p>
      {run.error && (
        <div className="mt-3 text-xs text-up">
          ❌ {run.error.response?.data?.detail || run.error.message}
        </div>
      )}
      {r && (
        <div className="mt-3 text-xs space-y-1.5">
          {r.market_view && <div className="text-muted">🌐 {r.market_view}</div>}
          <div>
            제안 {r.picks?.length ?? 0}건 ·
            게이트 탈락 {r.rejected?.length ?? 0}건
            {r.note && <span className="text-muted"> — {r.note}</span>}
          </div>
        </div>
      )}
    </Card>
  );
}

/* ── 대화형 규칙 학습 패널 ─────────────────────── */
function LearnPanel() {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const learn = useMutation({
    mutationFn: () => endpoints.learn(text),
    onSuccess: (d) => {
      if (d?.ok) {
        setText("");
        qc.invalidateQueries({ queryKey: ["proposals"] });
      }
    },
  });
  const r = learn.data;
  const EXAMPLES = [
    "평단 대비 15% 이상 수익이면 절반 익절하는 게 좋대",
    "고점 대비 5% 하락하면 트레일링 스톱으로 전량 매도해줘",
    "PER이 업종 평균의 1.5배를 넘으면 매수를 피하는 게 좋대",
    "당일 3% 이상 급등한 종목은 추격 매수하면 안 된대",
  ];
  return (
    <Card title="대화형 전략 학습">
      <p className="text-xs text-muted mb-3">
        투자하며 배운 내용을 문장으로 적으면, AI가 실행 가능한 매매 규칙으로 변환하고
        FinShibainu 자료로 교차 검증한 뒤 <span className="text-gold">제안</span>합니다.
      </p>
      <div className="flex gap-2">
        <input value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && text.trim() && learn.mutate()}
          placeholder="예: PER이 너무 높으면 매수를 피하는 게 좋대"
          className="flex-1 bg-paper border border-ink-line rounded-lg px-3 py-2 text-sm
                     placeholder:text-muted focus:outline-none focus:border-gold/60" />
        <button onClick={() => learn.mutate()} disabled={!text.trim() || learn.isPending}
          className="px-4 py-2 rounded-lg text-sm font-medium bg-gold text-ink
                     hover:brightness-110 disabled:opacity-40">
          {learn.isPending ? "분석 중…" : "규칙화"}
        </button>
      </div>

      <div className="mt-2.5 flex flex-wrap gap-1.5">
        {EXAMPLES.map((ex) => (
          <button key={ex} onClick={() => setText(ex)}
            className="text-[11px] px-2 py-1 rounded-full border border-ink-line
                       text-muted hover:text-white hover:border-muted">
            {ex.slice(0, 22)}…
          </button>
        ))}
      </div>

      {/* 네트워크/서버 에러 */}
      {learn.isError && (
        <div className="mt-3 text-xs text-up border border-up/40 rounded p-3">
          ❌ 요청 실패: {learn.error?.response?.data?.detail || learn.error?.message}
          <div className="text-muted mt-1">
            OpenAI API 키가 유효한지, 서버가 실행 중인지 확인하세요.
          </div>
        </div>
      )}

      {/* ok:false — 되물음 / 미지원 / 규칙 아님 / 서버측 에러 */}
      {r && !r.ok && (
        <div className="mt-3 text-xs border border-ink-line rounded p-3">
          {r.claim && <div className="mb-1">인식한 내용: <span className="text-white">{r.claim}</span></div>}
          <div className="text-muted">{r.message || r.error || "규칙으로 변환하지 못했습니다."}</div>
          {r.questions?.length > 0 && (
            <ul className="mt-1.5 list-disc list-inside text-gold">
              {r.questions.map((q, i) => <li key={i}>{q}</li>)}
            </ul>
          )}
          {r.errors?.length > 0 && (
            <ul className="mt-1.5 list-disc list-inside text-up">
              {r.errors.map((e, i) => <li key={i}>{e}</li>)}
            </ul>
          )}
        </div>
      )}

      {/* 성공 */}
      {r?.ok && (
        <div className="mt-3 text-xs border border-down/40 rounded p-3">
          <div className="text-down">✅ 규칙 제안 생성됨 — 아래 승인 큐에서 검토 후 승인하세요.</div>
          <div className="mt-1.5 text-muted">
            <b className="text-white">{r.title}</b> · {r.explanation}
          </div>
          {r.rag?.note && (
            <div className="mt-1 text-muted">📚 {r.rag.note}</div>
          )}
          {r.feedback?.comment && (
            <div className={`mt-1.5 px-2 py-1.5 rounded border ${
              r.feedback.practicality === "impractical" ? "border-up/40 text-up"
                : r.feedback.practicality === "caution" ? "border-gold/40 text-gold"
                : "border-down/40 text-down"}`}>
              🤖 {r.feedback.practicality === "impractical" ? "실용성 낮음"
                  : r.feedback.practicality === "caution" ? "주의" : "합리적"}
              {" — "}{r.feedback.comment}
            </div>
          )}
          {r.conflicts?.length > 0 && (
            <div className="mt-1 text-up">⚠ 상충: {r.conflicts.join(" / ")}</div>
          )}
          {r.warning && <div className="mt-1 text-up">⚠ {r.warning}</div>}
        </div>
      )}
    </Card>
  );
}

/* ── 목표비중 대화 조정 패널 ─────────────────────── */
function WeightPanel() {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const adjust = useMutation({
    mutationFn: () => endpoints.adjustWeight(text),
    onSuccess: (d) => {
      if (d?.ok) { setText(""); qc.invalidateQueries({ queryKey: ["proposals"] }); }
    },
  });
  const r = adjust.data;
  const EX = ["삼성전자를 40%로 올려줘", "SK하이닉스 비중 10%로 줄여줘", "현대차 15% 새로 담아줘"];
  return (
    <Card title="목표비중 조정 (대화)">
      <p className="text-xs text-muted mb-3">
        기존 종목의 목표비중을 대화로 바꿉니다. "삼성전자 40%로 올려줘" →
        <span className="text-gold"> 변경 제안</span> → 승인하면 다음 사이클부터 반영됩니다.
      </p>
      <div className="flex gap-2">
        <input value={text} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && text.trim() && adjust.mutate()}
          placeholder="예: 삼성전자를 40%로 올려줘"
          className="flex-1 bg-paper border border-ink-line rounded-lg px-3 py-2 text-sm
                     placeholder:text-muted focus:outline-none focus:border-gold/60" />
        <button onClick={() => adjust.mutate()} disabled={!text.trim() || adjust.isPending}
          className="px-4 py-2 rounded-lg text-sm font-medium bg-gold text-ink
                     hover:brightness-110 disabled:opacity-40">
          {adjust.isPending ? "분석 중…" : "조정"}
        </button>
      </div>
      <div className="mt-2.5 flex flex-wrap gap-1.5">
        {EX.map((ex) => (
          <button key={ex} onClick={() => setText(ex)}
            className="text-[11px] px-2 py-1 rounded-full border border-ink-line
                       text-muted hover:text-white hover:border-muted">
            {ex}
          </button>
        ))}
      </div>
      {adjust.isError && (
        <div className="mt-3 text-xs text-up">❌ {adjust.error?.response?.data?.detail || adjust.error?.message}</div>
      )}
      {r && !r.ok && (
        <div className="mt-3 text-xs text-muted border border-ink-line rounded p-3">
          {r.message || r.error}
        </div>
      )}
      {r?.ok && (
        <div className="mt-3 text-xs border border-down/40 rounded p-3 text-down">
          ✅ {r.name} 비중을 {r.new_weight}%로 조정하는 제안 생성됨
          <span className="text-muted"> (주식 합계 {r.total_stock_pct}%)</span> — 아래에서 승인하세요.
        </div>
      )}
    </Card>
  );
}

export default function LabPage() {
  const proposals = useQuery({
    queryKey: ["proposals"], queryFn: () => endpoints.proposals("pending"),
    refetchInterval: 15_000,
  });
  const items = proposals.data || [];
  return (
    <div className="p-8 max-w-5xl mx-auto">
      <header className="mb-6">
        <h1 className="font-display text-2xl font-bold tracking-tight">전략 연구소</h1>
        <p className="text-muted text-sm mt-1">
          AI가 제안하고, 사람이 승인해야 전략이 바뀝니다
        </p>
      </header>

      <div className="grid gap-6">
        <StrategyStatus />
        <div className="grid md:grid-cols-2 gap-6 items-start">
          <DiscoveryPanel />
          <LearnPanel />
        </div>
        <WeightPanel />

        <Card title={`전략 변경 제안 ${items.length ? `(${items.length})` : ""}`}>
          {!items.length && (
            <div className="text-muted text-sm py-6 text-center">
              대기 중인 제안이 없습니다. 위에서 발굴이나 학습을 실행해보세요.
            </div>
          )}
          <div className="space-y-3">
            {items.map((p) => <ProposalCard key={p.id} p={p} />)}
          </div>
        </Card>
      </div>
    </div>
  );
}
