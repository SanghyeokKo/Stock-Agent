import axios from "axios";

export const api = axios.create({ baseURL: "/api" });

export const endpoints = {
  // 포트폴리오
  portfolioSummary: () => api.get("/v1/portfolio/summary").then((r) => r.data),
  holdings: () => api.get("/v1/portfolio/holdings").then((r) => r.data),
  // 종목
  quote: (symbol) => api.get(`/v1/stocks/${symbol}/quote`).then((r) => r.data),
  batchQuotes: (symbols) =>
    api.get("/v1/stocks/quotes", { params: { symbols: symbols.join(",") } }).then((r) => r.data),
  marketIndices: () => api.get("/v1/market/indices").then((r) => r.data),
  ranking: (type = "MARKET_TRADING_AMOUNT", count = 15) =>
    api.get("/v1/stocks/ranking", { params: { type, count } }).then((r) => r.data),
  candles: (symbol, count = 120) =>
    api.get(`/v1/stocks/${symbol}/candles`, { params: { count } }).then((r) => r.data),
  // 자동매매
  strategy: () => api.get("/v1/trading/strategy").then((r) => r.data),
  rules: (status) =>
    api.get("/v1/trading/rules", { params: { status } }).then((r) => r.data),
  ruleHealth: () => api.get("/v1/trading/rule-health").then((r) => r.data),
  decisions: (limit = 10) =>
    api.get("/v1/trading/decisions", { params: { limit } }).then((r) => r.data),
  daemonStatus: () => api.get("/v1/trading/daemon/status").then((r) => r.data),
  runCycle: () => api.post("/v1/trading/cycle/run").then((r) => r.data),
  approvals: () => api.get("/v1/trading/approvals").then((r) => r.data),
  // qty=null이면 제안 전량 승인. 숫자를 주면 그 수량만 주문한다(증량은 서버가 거부).
  approveProposal: (id, qty = null) =>
    api.post(`/v1/trading/approvals/${id}/approve`, { qty }).then((r) => r.data),
  rejectProposal: (id, note) =>
    api.post(`/v1/trading/approvals/${id}/reject`, { note }).then((r) => r.data),
  setMode: (mode, confirm = "") =>
    api.post("/v1/trading/mode", { mode, confirm }).then((r) => r.data),
  saveReview: (id, note) =>
    api.patch(`/v1/trading/decisions/${id}/review`, { note }).then((r) => r.data),
  daemonStart: () => api.post("/v1/trading/daemon/start").then((r) => r.data),
  daemonPause: () => api.post("/v1/trading/daemon/pause").then((r) => r.data),
  daemonKill: () => api.post("/v1/trading/daemon/kill").then((r) => r.data),
  trades: (limit = 20) =>
    api.get("/v1/trading/trades", { params: { limit } }).then((r) => r.data),
  reconcile: () => api.post("/v1/trading/trades/reconcile").then((r) => r.data),
  // Stage D: 전략 연구소
  searchStocks: (q) =>
    api.get("/v1/lab/stocks/search", { params: { q } }).then((r) => r.data),
  discover: (market = "KOSPI") =>
    api.post("/v1/lab/discover", { market }).then((r) => r.data),
  learn: (message, conversationId) =>
    api.post("/v1/lab/learn", { message, conversation_id: conversationId }).then((r) => r.data),
  adjustWeight: (message, conversationId) =>
    api.post("/v1/lab/adjust-weight", { message, conversation_id: conversationId }).then((r) => r.data),
  refineProposal: (id, instruction) =>
    api.post(`/v1/lab/proposals/${id}/refine`, { instruction }).then((r) => r.data),
  proposals: (status = "pending") =>
    api.get("/v1/lab/proposals", { params: { status } }).then((r) => r.data),
  approveProposalStrategy: (id, note = "", overrides = null) =>
    api.post(`/v1/lab/proposals/${id}/approve`, { note, overrides }).then((r) => r.data),
  retireRule: (ruleId, note = "") =>
    api.post(`/v1/trading/rules/${ruleId}/retire`, null, { params: { note } }).then((r) => r.data),
  rejectProposalStrategy: (id, note = "") =>
    api.post(`/v1/lab/proposals/${id}/reject`, { note }).then((r) => r.data),

  // 챗봇 (Phase 1)
  chat: (message, threadId) =>
    api.post("/chat", { message, thread_id: threadId }).then((r) => r.data),
};
