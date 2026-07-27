export const won = (n) =>
  n == null ? "—" : new Intl.NumberFormat("ko-KR").format(Math.round(n)) + "원";

export const pct = (n, digits = 2) =>
  n == null ? "—" : `${n >= 0 ? "+" : ""}${n.toFixed(digits)}%`;

// 한국식: 상승 적색(up), 하락 청색(down)
export const signColor = (n) =>
  n == null ? "text-muted" : n > 0 ? "text-up" : n < 0 ? "text-down" : "text-muted";
