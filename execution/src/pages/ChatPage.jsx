import { useEffect, useRef, useState } from "react";
import { marked } from "marked";
import { endpoints } from "../api/client.js";

const THREAD_KEY = "stock_agent_thread_id";

const EXAMPLES = [
  { tag: "시세 조회", text: "삼성전자 지금 얼마야?" },
  { tag: "잔고 조회", text: "내 주식 잔고 얼마야?" },
  { tag: "뉴스 검색", text: "테슬라 최근 뉴스 요약해줘" },
  { tag: "투자 지식 (RAG)", text: "DSR과 DTA의 차이가 뭐야?" },
  { tag: "포트폴리오 제안", text: "삼성전자 20%, SK하이닉스 30%로 리밸런싱 추천해줘" },
];

function PortfolioCard({ data }) {
  return (
    <div className="mt-3 border border-ink-line rounded-lg p-4 bg-ink">
      <div className="text-xs text-muted uppercase tracking-wide mb-3">📊 포트폴리오 제안</div>
      {(data.추천목록 || []).map((it) => (
        <div key={it.종목명} className="py-2.5 border-b border-ink-line/50 last:border-0">
          <div className="flex justify-between items-center">
            <span className="font-medium">{it.종목명}</span>
            <span className="text-xs tabular px-2 py-0.5 rounded-full bg-down/15 text-down">
              {it.추천비중}%
            </span>
          </div>
          <p className="text-sm text-muted mt-1">{it.투자포인트}</p>
        </div>
      ))}
      {data.총평 && (
        <div className="mt-3 text-sm text-gold/90 bg-gold/5 border border-gold/20 rounded p-3">
          💡 {data.총평}
        </div>
      )}
    </div>
  );
}

function Bubble({ msg }) {
  const isUser = msg.role === "user";
  // structured_output이 카드로 표시되면 텍스트의 json 코드블록은 중복이므로 제거
  const content = msg.structured
    ? msg.content.replace(/```json[\s\S]*?```/g, "").trim()
    : msg.content;

  return (
    <div className={`flex gap-3 ${isUser ? "justify-end" : ""}`}>
      {!isUser && (
        <div className="h-8 w-8 shrink-0 rounded-full bg-gold/15 text-gold
                        flex items-center justify-center text-sm">AI</div>
      )}
      <div className={`max-w-[80%] rounded-xl px-4 py-3 text-sm leading-relaxed ${
          isUser ? "bg-down/15 border border-down/25"
                 : "bg-ink-soft border border-ink-line"}`}>
        {msg.intent && (
          <div className="text-[10px] font-mono text-gold mb-2">intent: {msg.intent}</div>
        )}
        {isUser
          ? <span>{content}</span>
          : <div className="chat-md" dangerouslySetInnerHTML={{ __html: marked.parse(content) }} />}
        {msg.structured && <PortfolioCard data={msg.structured} />}
      </div>
    </div>
  );
}

export default function ChatPage() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [threadId, setThreadId] = useState(() => localStorage.getItem(THREAD_KEY));
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const send = async (text) => {
    const q = (text ?? input).trim();
    if (!q || busy) return;
    setInput("");
    setBusy(true);
    setMessages((m) => [...m, { role: "user", content: q }]);
    try {
      const data = await endpoints.chat(q, threadId);
      setThreadId(data.thread_id);
      localStorage.setItem(THREAD_KEY, data.thread_id);
      setMessages((m) => [...m, {
        role: "bot", content: data.reply,
        intent: data.intent, structured: data.structured_output,
      }]);
    } catch (e) {
      setMessages((m) => [...m, {
        role: "bot",
        content: `❌ 오류: ${e.response?.data?.detail || e.message}`,
      }]);
    } finally {
      setBusy(false);
    }
  };

  const newChat = () => {
    localStorage.removeItem(THREAD_KEY);
    setThreadId(null);
    setMessages([]);
  };

  return (
    <div className="h-screen flex flex-col">
      <header className="px-8 py-5 border-b border-ink-line flex items-center justify-between">
        <div>
          <h1 className="font-display text-xl font-bold tracking-tight">AI 투자 가이드</h1>
          <p className="text-xs text-muted font-mono mt-0.5">
            thread: {threadId ?? "새 대화"}
          </p>
        </div>
        <button onClick={newChat}
          className="px-3 py-1.5 rounded-lg text-xs bg-paper hover:bg-ink-line transition">
          새 대화
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-8 py-6 space-y-4">
        {messages.length === 0 && (
          <div className="max-w-lg mx-auto text-center pt-10">
            <p className="text-muted text-sm mb-5">무엇을 도와드릴까요? 예시를 눌러보세요.</p>
            <div className="grid sm:grid-cols-2 gap-2.5 text-left">
              {EXAMPLES.map((ex) => (
                <button key={ex.text} onClick={() => send(ex.text)}
                  className="border border-ink-line rounded-lg px-4 py-3 text-sm
                             hover:border-gold/50 hover:bg-gold/5 transition">
                  <span className="block text-[10px] uppercase tracking-wide text-muted mb-1">
                    {ex.tag}
                  </span>
                  {ex.text}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => <Bubble key={i} msg={m} />)}
        {busy && (
          <div className="flex gap-3">
            <div className="h-8 w-8 rounded-full bg-gold/15 text-gold
                            flex items-center justify-center text-sm">AI</div>
            <div className="bg-ink-soft border border-ink-line rounded-xl px-4 py-3
                            text-sm text-muted animate-pulse">생각 중…</div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="px-8 py-4 border-t border-ink-line">
        <div className="flex gap-2 max-w-3xl mx-auto">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && send()}
            placeholder="질문을 입력하세요"
            className="flex-1 bg-paper border border-ink-line rounded-lg px-4 py-2.5 text-sm
                       placeholder:text-muted focus:outline-none focus:border-gold/60"
          />
          <button onClick={() => send()} disabled={busy}
            className="px-5 py-2.5 rounded-lg text-sm font-medium bg-gold text-ink
                       hover:brightness-110 disabled:opacity-40 transition">
            전송
          </button>
        </div>
        <p className="text-center text-[11px] text-muted mt-2.5">
          본 답변은 정보 제공 목적이며 투자 권유가 아닙니다.
        </p>
      </div>
    </div>
  );
}
