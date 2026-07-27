# Phase 2 백엔드 스캐폴드 — 통합 가이드

## 이 폴더의 위치
`stock-agent/` 프로젝트 루트에 **그대로 병합**한다 (db/, strategy/, trading/, api/,
tests/, server_phase2.py 등이 main.py와 같은 레벨에 오도록).
Phase 1의 brokers/, config.py를 import하므로 반드시 같은 루트여야 함.

## 설치 및 기동 순서
```bash
# 1) PostgreSQL (Docker)
docker run -d --name stockdb -p 5432:5432 -e POSTGRES_PASSWORD=dev postgres:16

# 2) 의존성
pip install -r requirements-phase2.txt

# 3) 브로커 팩토리 교체 + .env 추가
#    patches/brokers_factory.py → brokers/factory.py 로 복사
#    .env에: QUOTE_BROKER_PROVIDER=kis  ORDER_BROKER_PROVIDER=kis
#    (config.py Settings에 두 필드 추가 — 없어도 os.getenv 폴백으로 동작)

# 4) 시드 (지표 화이트리스트 + 기본 전략 + 기본 규칙 4종)
python -m db.seed

# 5) 서버 (Phase 1 server.py와 별개 포트)
python server_phase2.py     # http://127.0.0.1:8001/docs
```

## 검증 시나리오 (Swagger에서)
1. `GET  /api/v1/trading/strategy` — 시드된 전략 확인
2. `GET  /api/v1/trading/rules?status=active` — 기본 규칙 4종 확인
3. `POST /api/v1/trading/cycle/run` — dry_run 사이클 수동 실행
4. `GET  /api/v1/trading/decisions` — 방금 사이클의 판단 로그 전체 확인
5. `POST /api/v1/trading/rules/propose` — 규칙 제안 (예: 고PER 제외)
   → proposed로 저장됨을 확인 → `/rules/{id}/approve` 로 승인 → 다음 cycle에 반영
6. `POST /api/v1/trading/daemon/start` — 스케줄 가동 (장시간 10:00 KST)

## 테스트
```bash
pytest tests/ -v     # Risk/Policy/Rule 엔진 — 배포 전 필수 통과
```

## 아직 없는 것 (의도적 — 게이트 순서)
- 주문 실행 모듈 (Step 5): cycle.py에는 주문 코드가 존재하지 않음 (물리 분리)
- LLM 분석 노드 (Stage C): analysis_stub.py가 자리만 지킴 — Gate 2 통과 후 교체
- 대화형 규칙 제안 서브그래프: /rules/propose API가 그 착륙 지점 (설계서 참조)
- 예수금 조회 TR, 캔들 API, HITL interrupt, WebSocket, React 프론트
