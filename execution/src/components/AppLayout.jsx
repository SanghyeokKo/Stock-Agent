import { Outlet, NavLink } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { endpoints } from "../api/client.js";

function DaemonPill() {
  const { data } = useQuery({
    queryKey: ["daemon"], queryFn: endpoints.daemonStatus, refetchInterval: 10000,
  });
  const running = data?.running;
  return (
    <span className="inline-flex items-center gap-2 text-xs font-mono">
      <span className={`h-2 w-2 rounded-full ${running ? "bg-up animate-pulse" : "bg-muted"}`} />
      <span className="text-muted">{running ? "데몬 가동중" : "데몬 정지"}</span>
    </span>
  );
}

const linkCls = ({ isActive }) =>
  `block px-4 py-2.5 rounded-lg text-sm transition ${
    isActive ? "bg-paper text-white" : "text-muted hover:text-white hover:bg-ink-soft"
  }`;

export default function AppLayout() {
  return (
    <div className="min-h-screen flex">
      {/* 사이드바 */}
      <aside className="w-56 shrink-0 border-r border-ink-line bg-ink-soft flex flex-col">
        <div className="px-5 py-6 border-b border-ink-line">
          <div className="font-display text-lg font-bold tracking-tight">
            QUANT<span className="text-gold">·</span>DESK
          </div>
          <div className="text-[11px] text-muted mt-1 font-mono">자동매매 콘솔</div>
        </div>
        <nav className="p-3 space-y-1 flex-1">
          <NavLink to="/" end className={linkCls}>포트폴리오</NavLink>
          <NavLink to="/stocks" className={linkCls}>시장</NavLink>
          <NavLink to="/trading" className={linkCls}>전략 · 판단로그</NavLink>
          <NavLink to="/lab" className={linkCls}>전략 연구소</NavLink>
          <NavLink to="/chat" className={linkCls}>AI 챗봇</NavLink>
        </nav>
        <div className="px-5 py-4 border-t border-ink-line">
          <DaemonPill />
        </div>
      </aside>
      {/* 본문 */}
      <main className="flex-1 min-w-0">
        <Outlet />
      </main>
    </div>
  );
}
