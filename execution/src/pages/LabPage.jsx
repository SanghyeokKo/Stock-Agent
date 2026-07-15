import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { endpoints } from "../api/client.js";
import { Card } from "../components/Card.jsx";
import { signColor } from "../lib/format.js";

/* ── 전략 제안 카드 (발굴/학습 공통) ───────────── */
function ProposalCard({ p }) {
  const qc = useQueryClient();
  const done = () => {
    qc.invalidateQueries({ queryKey: ["proposals"] });
    qc.invalidateQueries({ queryKey: ["strategy"] });
    qc.invalidateQueries({ queryKey: ["rules"] });
  };
  const approve = useMutation({
    mutationFn: () => endpoints.approveProposalStrategy(p.id), onSuccess: done,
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
            <div>{p.impact_preview.summary}</div>
          )}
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
      if (d.ok) { setText(""); qc.invalidateQueries({ queryKey: ["proposals"] }); }
    },
  });
  const r = learn.data;
  const EXAMPLES = [
    "PER이 업종 평균의 1.5배를 넘으면 고평가라 매수를 피하는 게 좋대",
    "평단 대비 10% 이상 손실이면 손절하는 게 원칙이라던데",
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

      {r && !r.ok && (
        <div className="mt-3 text-xs border border-ink-line rounded p-3">
          <div className="text-muted">{r.message}</div>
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
      {r?.ok && (
        <div className="mt-3 text-xs text-down">
          ✅ 규칙 제안 생성됨 — 아래 승인 큐에서 검토하세요.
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
        <div className="grid md:grid-cols-2 gap-6 items-start">
          <DiscoveryPanel />
          <LearnPanel />
        </div>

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
