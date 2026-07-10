export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        // 다크 슬레이트 금융 팔레트
        ink: { DEFAULT: "#0d1117", soft: "#161b22", line: "#232a34" },
        paper: "#1c2230",
        muted: "#8b95a5",
        // 한국식 등락 컬러 (상승=적, 하락=청)
        up: "#e0483d",
        down: "#3d7de0",
        gold: "#c9a35b",   // 시그니처 액센트 (골드)
      },
      fontFamily: {
        display: ["'Space Grotesk'", "system-ui", "sans-serif"],
        body: ["'Inter'", "system-ui", "sans-serif"],
        mono: ["'IBM Plex Mono'", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
