/* 판단 근거 상세 — 복기 메모를 쓰려면 근거가 같은 화면에 있어야 한다.
 *
 * 사용법: TradingPage.jsx 의 판단 로그 카드 안, 복기 메모 입력창 '위'에
 *   <DecisionDetail d={d} />
 * 한 줄만 넣으면 된다. (d = /decisions 응답의 항목 하나)
 *
 * 이 파일 전체를 src/components/DecisionDetail.jsx 로 저장하고
 * TradingPage.jsx 상단에 import 하세요:
 *   import DecisionDetail from "../components/DecisionDetail.jsx";
 */
import { useState } from "react";

const STEP_LABEL = {
  rebalance_buy: "리밸런싱 매수 후보",
  rebalance_sell: "리밸런싱 매도 후보",
  exit_trigger: "매도 트리거",
  entry_filter: "진입 필터",
  position_limit: "비중 상한",
  veto: "전체 정지",
  llm_veto: "LLM 거부권",
};

function num(v, digits = 2) {
  if (v === null || v === undefined) return "—";
  return typeof v === "number" ? v.toFixed(digits).replace(/\.00$/, "") : v;
}

function won(v) {
  if (v === null || v === undefined) return "—";
  return Math.round(v).toLocaleString("ko-KR") + "원";
}

function signCls(v) {
  if (v === null || v === undefined) return "text-muted";
  return v > 0 ? "text-up" : v < 0 ? "text-down" : "text-muted";
}

export default function DecisionDetail({ d }) {
  const [open, setOpen] = useState(false);

  const audit = d.policy_audit || [];
  const signals = d.signals_summary || {};
  const stocks = d.llm?.stocks || [];
  const news = d.llm?.news_used || {};
  const newsErrors = d.llm?.news_errors || {};
  const conflicts = d.llm?.shared_evidence_conflicts || [];
  const qh = d.quote_health;
  const dormant = d.dormant_rules || [];
  const quoteErrors = d.quote_errors || {};

  // 접힌 상태에서도 '한 줄 요약'은 보여준다 — 펼치지 않아도 판단이 되도록
  const removed = audit.filter((a) => a.removed || a.step === "llm_veto");
  const summaryLine =
    audit.length === 0
      ? "주문 후보가 생성되지 않음 (목표 비중과의 편차가 임계값 미만)"
      : removed.length > 0
      ? `후보 ${audit.filter((a) => a.step?.startsWith("rebalance")).length}건 중 ${removed.length}건이 규칙/거부권에 걸러짐`
      : `후보 ${audit.length}건 생성`;

  return (
    <div className="mt-3 border-t border-ink-line/60 pt-3">
      <button
        onClick={() => setOpen(!open)}
        className="w-full flex items-center justify-between text-left group"
      >
        <span className="text-xs text-muted group-hover:text-white transition">
          {open ? "▼" : "▶"} 판단 근거 상세
        </span>
        <span className="text-[11px] text-muted">{summaryLine}</span>
      </button>

      {open && (
        <div className="mt-3 space-y-4 text-xs">
          {/* ── 경고 배너 ── */}
          {(dormant.length > 0 ||
            Object.keys(quoteErrors).length > 0 ||
            qh?.fallback_used?.length > 0) && (
            <div className="rounded border border-gold/40 px-2.5 py-2 space-y-1">
              {dormant.length > 0 && (
                <div className="text-gold">
                  ⚠ 휴면 규칙 (지표 없어 미발동): {dormant.join(", ")}
                </div>
              )}
              {qh?.fallback_used?.length > 0 && (
                <div className="text-muted">
                  ℹ 시세 KIS 폴백 사용: {qh.fallback_used.join(", ")}
                </div>
              )}
              {Object.entries(quoteErrors).map(([sym, err]) => (
                <div key={sym} className="text-up">
                  ⚠ {sym} 시세 실패: {String(err).slice(0, 80)}
                </div>
              ))}
            </div>
          )}

          {/* ── ① 왜 이 결론인가 ── */}
          <section>
            <div className="text-muted mb-1.5">① 판단 과정</div>
            {audit.length === 0 ? (
              <div className="text-muted pl-2">
                주문 후보 없음 — 모든 종목이 목표 비중 근처에 있어 조정이 불필요했습니다.
              </div>
            ) : (
              <ul className="space-y-1 pl-2">
                {audit.map((a, i) => {
                  const isRemoval = a.removed || a.step === "llm_veto";
                  return (
                    <li key={i} className="flex items-start gap-2">
                      <span className={isRemoval ? "text-up" : "text-down"}>
                        {isRemoval ? "✕" : "+"}
                      </span>
                      <span className="flex-1">
                        <span className="font-mono">{a.symbol}</span>{" "}
                        <span className="text-muted">
                          {STEP_LABEL[a.step] || a.step}
                        </span>
                        {a.drift !== undefined && (
                          <span className="text-muted"> · 편차 {num(a.drift)}%</span>
                        )}
                        {a.rule && <span className="text-gold"> · {a.rule}</span>}
                        {a.note && <span className="text-muted"> · {a.note}</span>}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {/* ── ② 종목 상태 ── */}
          {Object.keys(signals).length > 0 && (
            <section>
              <div className="text-muted mb-1.5">② 종목 상태</div>
              <div className="overflow-x-auto">
                <table className="w-full tabular">
                  <thead className="text-muted text-[11px]">
                    <tr className="border-b border-ink-line/50">
                      <th className="text-left font-normal py-1">종목</th>
                      <th className="text-right font-normal">현재가</th>
                      <th className="text-right font-normal">비중/목표</th>
                      <th className="text-right font-normal">편차</th>
                      <th className="text-right font-normal">당일</th>
                      <th className="text-right font-normal">PER</th>
                      <th className="text-right font-normal">감성</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(signals).map(([sym, m]) => (
                      <tr key={sym} className="border-b border-ink-line/30">
                        <td className="py-1 font-mono">{sym}</td>
                        <td className="text-right">{won(m.current_price)}</td>
                        <td className="text-right text-muted">
                          {num(m.weight_pct, 1)}/{num(m.target_weight_pct, 0)}%
                        </td>
                        <td className={`text-right ${signCls(m.drift_pct)}`}>
                          {num(m.drift_pct, 1)}%
                        </td>
                        <td className={`text-right ${signCls(m.daily_change_pct)}`}>
                          {num(m.daily_change_pct, 2)}%
                        </td>
                        <td className="text-right text-muted">{num(m.per, 1)}</td>
                        <td className={`text-right ${signCls(m.news_sentiment)}`}>
                          {num(m.news_sentiment, 1)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* ── ③ LLM 판단 + 게이트 ── */}
          {stocks.length > 0 && (
            <section>
              <div className="text-muted mb-1.5">
                ③ LLM 판단 {d.llm?.model && <span>({d.llm.model})</span>}
              </div>
              {d.llm?.summary && (
                <div className="text-muted mb-2 pl-2">{d.llm.summary}</div>
              )}
              <div className="space-y-2 pl-2">
                {stocks.map((st) => (
                  <div key={st.symbol}>
                    <div className="flex items-center gap-2">
                      <span className="font-mono">{st.symbol}</span>
                      <span className={signCls(st.sentiment)}>
                        감성 {num(st.sentiment, 1)}
                      </span>
                      <span className="text-muted">
                        확신 {num(st.confidence, 1)}
                        {st.raw_confidence !== st.confidence && (
                          <span> (원본 {num(st.raw_confidence, 1)})</span>
                        )}
                      </span>
                      <span
                        className={st.gate_passed ? "text-down" : "text-up"}
                      >
                        {st.gate_passed ? "게이트 통과" : "게이트 탈락"}
                      </span>
                    </div>
                    {!st.gate_passed && st.gate_failed?.length > 0 && (
                      <div className="text-up pl-4">
                        ↳ 탈락 항목: {st.gate_failed.join(", ")}
                        <span className="text-muted">
                          {" "}
                          → 이 종목의 LLM 판단은 무효 처리됨
                        </span>
                      </div>
                    )}
                    {/* 실제로 걸린 문구와 문맥 — 오탐인지 눈으로 판별하기 위함 */}
                    {st.forbidden_hits?.length > 0 && (
                      <div className="text-up pl-4">
                        ↳ 위험문구 매칭:{" "}
                        <span className="font-mono">
                          {st.forbidden_hits.join(" / ")}
                        </span>
                      </div>
                    )}
                    {/* LLM 출력 원문 (자르지 않는다) */}
                    {st.reasoning && (
                      <div className="text-muted pl-4">근거: {st.reasoning}</div>
                    )}
                    {st.counter_evidence && (
                      <div className="text-muted pl-4">
                        반대: {st.counter_evidence}
                      </div>
                    )}
                    {st.invalidation_condition && (
                      <div className="text-muted pl-4">
                        무효화 조건: {st.invalidation_condition}
                      </div>
                    )}
                    {st.max_loss_scenario && (
                      <div className="text-muted pl-4">
                        손실 시나리오: {st.max_loss_scenario}
                      </div>
                    )}
                    {st.evidence_ids?.length > 0 && (
                      <div className="text-muted pl-4">
                        인용: {st.evidence_ids.join(", ")}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* ── ④ LLM이 본 뉴스 ── */}
          {(Object.keys(news).length > 0 ||
            Object.keys(newsErrors).length > 0) && (
            <section>
              <div className="text-muted mb-1.5">
                ④ LLM이 본 뉴스 ({Object.keys(news).length}건)
                <span className="ml-2 text-[11px]">
                  ※ 종목과 무관한 기사가 많으면 감성 점수를 신뢰하기 어렵습니다
                </span>
              </div>
              <ul className="space-y-1 pl-2">
                {Object.entries(news).map(([nid, it]) => {
                  let host = "";
                  try {
                    host = new URL(it.url).hostname.replace("www.", "");
                  } catch {
                    host = "";
                  }
                  return (
                    <li key={nid} className="flex items-start gap-2">
                      <span className="font-mono text-muted shrink-0">{nid}</span>
                      <span className="font-mono text-muted shrink-0">
                        [{(it.symbols || [it.symbol]).join(", ")}]
                        {(it.symbols || []).length > 1 && " [공통]"}
                      </span>
                      <span className="flex-1 min-w-0">
                        {it.url ? (
                          <a
                            href={it.url}
                            target="_blank"
                            rel="noreferrer"
                            className="hover:text-gold transition"
                          >
                            {it.title}
                          </a>
                        ) : (
                          it.title
                        )}
                        <span className="text-muted"> · {host}</span>
                      </span>
                    </li>
                  );
                })}
              </ul>

              {/* 수집 실패를 '기사 없음'과 같은 화면으로 두면 며칠간 모른다 */}
              {Object.entries(newsErrors).map(([sym, err]) => (
                <div key={sym} className="text-down text-[11px] mt-1 pl-2">
                  ⚠️ 뉴스 수집 실패 [{sym}] {err}
                </div>
              ))}

              {/* 같은 기사에 반대 감성 — 비교 기사면 정상이라 차단은 하지 않는다 */}
              {conflicts.length > 0 && (
                <div className="mt-2 pl-2 text-[11px]">
                  <div className="text-muted">
                    ※ 같은 기사에 상반된 감성 ({conflicts.length}건) — 비교 기사라면
                    정상일 수 있으니 근거 설명을 확인하세요
                  </div>
                  {conflicts.map((c) => (
                    <div key={c.news_id} className="text-muted">
                      {c.news_id} {c.title} ·{" "}
                      {Object.entries(c.sentiments)
                        .map(([s, v]) => `${s} ${num(v, 2)}`)
                        .join(", ")}
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </div>
  );
}
