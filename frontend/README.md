# Stock Agent Frontend (Phase 2 · Step 3)

React + Vite + Tailwind + React Query 대시보드.

## 실행
```bash
npm install
npm run dev        # http://localhost:5173
```
백엔드(python server.py, 포트 8000)가 함께 실행 중이어야 합니다.
Vite 프록시가 /api 요청을 8000으로 전달하므로 CORS 설정 불필요.

## 화면
- `/`         포트폴리오 대시보드 (총자산·자산구성 도넛·보유종목)
- `/trading`  전략/규칙/데몬 제어 + 판단 로그 (리스크 검증 상세 열람)

## 다음(Step 3 잔여)
- 종목 검색/상세 페이지(캔들차트) — TradingView Lightweight Charts
- WebSocket 실시간 시세
- 챗봇 패널 이식(Phase 1)
