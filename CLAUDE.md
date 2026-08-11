# AI 주식 자동매매 플랫폼 — 프로젝트 컨텍스트

> 이 파일은 Claude Code가 프로젝트를 이해하기 위한 문서다.
> 코드 수정 전 반드시 읽고, 아래 설계 원칙을 지킬 것.

---

## 프로젝트 개요

KIS 모의투자 계좌로 운영하는 AI 자동매매 시스템.
현재 **approval 모드**(사람 승인 후 주문)로 4주 관찰 검증 중이다.

- Python + FastAPI + PostgreSQL + SQLAlchemy
- 프론트: React + Vite + TailwindCSS (`frontend/`)
- LLM: OpenAI gpt-4o (분석), gpt-4o-mini (라우팅)
- 브랜치: `phase_2`

---

## 설계 원칙 (반드시 지킬 것)

### 1. 4계층 분리
```
Signal(코드) → Analysis(LLM 의견만) → Policy(코드) → Risk(코드) → 사람 승인
```
**"명백한 오류는 코드가 막고, 애매한 건 사람이 결정, LLM은 조언만"**

LLM은 절대 계산하지 않는다. 수치는 Signal Engine이 계산해 표로 제공하고,
LLM은 뉴스 감성과 확신도만 평가한다.

### 2. 물리적 분리 (단일 경로 원칙)
| 동작 | 유일한 경로 |
|---|---|
| 주문 실행 | `execution/order_executor.py` |
| 전략 변경 | `learning/applier.py` |
| 체결 확인·취소 | `execution/fill_manager.py` |

다른 모듈에서 이 동작을 직접 하면 안 된다. discovery·learning은 execution을 import하지 않는다.

### 3. 조용한 실패 금지 ★
**자동매매에서 가장 위험한 패턴이다. 이 프로젝트에서 반복해서 발생한 버그다.**

```python
# 금지 — 실패가 '정상'으로 위장된다
except Exception:
    return []

# 권장 — 실패 원인을 남기거나, 호출자가 판단할 수 있게 한다
except Exception as e:
    return [], {"error": str(e)}
```

특히 **데이터 수집 실패가 '판단 결과'처럼 기록되면 안 된다.**
시세가 전멸했는데 `no_action`으로 끝나면, 무인 운영에서 며칠간 눈치채지 못한다.

### 4. 브로커 분담 (혼동 주의)
| 용도 | 브로커 | 함수 |
|---|---|---|
| 시세·등락률·캔들·랭킹·지수 | 토스 | `get_quote_broker()` |
| **재무지표(PER/PBR/ROE)** | **KIS** | `get_order_broker()` |
| 주문·잔고·체결 | KIS | `get_order_broker()` |

⚠️ 재무지표는 KIS TR로만 조회 가능하다.
`brokers/fundamentals.py`에서 `get_quote_broker()`를 쓰면 TossClient가 반환되어
모든 지표가 null이 되고, 관련 규칙이 조용히 휴면 상태가 된다. (실제 발생했던 버그)

### 5. 시세는 단일 실패점을 두지 않는다
토스는 IP 허용목록 기반이라 공인 IP가 바뀌면 403으로 전면 실패한다.
`brokers/quotes.py`가 토스 실패 시 KIS로 폴백한다. 전 종목 실패 시에만 사이클을 중단한다.

---

## 디렉터리 구조

```
api/              FastAPI 라우터
  trading.py        전략·규칙·데몬·판단로그·승인큐·체결
  portfolio.py      대시보드 (총자산·손익)
  stocks.py         시세·캔들·랭킹·지수
  strategy_lab.py   종목 발굴·규칙 학습·비중 조정
  realized_pnl.py   실현손익 FIFO 계산

brokers/          외부 연동 (어댑터 패턴)
  factory.py        get_broker / get_quote_broker / get_order_broker
  kis.py            한국투자증권
  toss.py           토스증권 (시세 전용)
  quotes.py         시세 폴백 계층 ★
  fundamentals.py   재무지표 (KIS 전용)
  cash.py           예수금·계좌 총계
  news.py           네이버 API HUB 뉴스 검색

strategy/         판단 로직
  signals.py        지표 계산 (LLM 개입 없음)
  analysis.py       LLM 분석 + 6문 게이트 ★
  policy.py         주문 후보 생성
  risk.py           리스크 검증
  dsl.py            규칙 DSL + 지표 화이트리스트
  rule_engine.py    규칙 발동·충돌 검사
  metric_health.py  휴면 규칙 진단

trading/
  cycle.py          매매 사이클 (수집→시그널→LLM→Policy→Risk→기록)
  daemon.py         스케줄러

execution/
  order_executor.py 주문 실행 (유일 경로)
  fill_manager.py   체결 확인·미체결 취소
  fill_utils.py     순수 로직 (테스트 가능)

discovery/
  screener.py       정량 스크리닝 (토스 거래대금 랭킹 기반)
  discover.py       LLM 종목 발굴

learning/
  rule_learner.py   대화 → 규칙 제안
  applier.py        제안 적용 (유일 경로)
  weight_adjuster.py 목표비중 대화 조정

db/
  models.py         SQLAlchemy 모델
  position_tracker.py 매수 후 고점 추적 (트레일링 스톱용)

scripts/
  inspect_cycle.py  ★ 사이클 진단 CLI (매일 사용)
  weekly_review.py  주간 성과
  backfill_outcomes.py 사후 성과 백필
```

---

## 핵심 개념

### 주문 생성 흐름
```
① 목표비중과의 편차 > 임계값(5%) → 후보 생성
② 활성 규칙(진입 필터 등)에 걸리면 → 제거
③ LLM 확신도 < 0.4 → 제거   ※ BUY만 해당, 매도는 거부권 없음
④ Risk 검증 통과 → OrderProposal(pending) 생성 (30분 만료)
⑤ 사람 승인 → order_executor 실행
```
후보가 전부 제거되면 `no_action`. **"할 일 없음"과 "다 걸러짐"은 다르다.**

### LLM 6문 게이트 (`strategy/analysis.py`)
LLM 판단은 6가지 검증을 모두 통과해야 유효하다.
하나라도 실패하면 `effective_confidence = 0` → 매수 후보 제거.

```
종목_화이트리스트 / 근거_충분(50자) / 반대근거_제시(30자)
무효화조건_명시(20자) / 손실시나리오(20자) / 출처_실재 / 위험문구_없음
```

출처 검증은 URL이 아니라 **뉴스 번호(N1, N2…)** 로 한다.
LLM에게 URL을 보여주지 않으므로 URL 환각이 불가능하다.

### 현재 설정
```
모드: approval
목표비중: 005930 30% / 000660 20% / 105560 7% / 012330 7%  (현금 36%)
활성 규칙 5개:
  급등 추격 금지(+5% 초과) / 손절선 -7% / 종목 쿨다운 3일(휴면)
  시장 급락 시 전체 정지(veto) / 고PER 매수 제외(PER>30)
```

---

## 알려진 이슈 (관찰 중)

| 이슈 | 반복 | 상태 |
|---|---|---|
| 뉴스 검색에 시황 기사가 섞임 | 7회 | **수정 완료** (관련성 랭킹 + 시황 1건 상한, 8/5 이후 0건) |
| 두 종목을 함께 다룬 기사가 양쪽 근거를 잠식 | 3회 | **수정 완료** (종목 간 후순위 + 번호 병합) |
| 게이트 무효화조건 미달 | 3회 | **개선 진행 중** |
| 게이트 '위험문구' 오탐 ("불확실성"의 '확실') | 3회 | **수정 완료** (부정 접두사 제외 + 매칭 문구 기록) |
| 체결 폴링이 한 번도 동작 안 함 (모의투자 output1 미제공 + 조회일 오류) | 상시 | **수정 완료** (버킷 대조로 전환, 8/11) |
| 주문 전송 타임아웃을 '주문거부'로 오기록 | 2회 | **수정 완료** (unconfirmed 분리) |
| veto가 손절까지 차단 | 1회 | 관찰 |
| stale 가드(±2%)가 변동성 장에서 좁음 | 1회 | 관찰 |
| `days_since_last_trade` None → 쿨다운 휴면 | 상시 | 미구현 지표 |
| 토스 403 (유동 IP) | 반복 | KIS 폴백으로 매매는 정상 |

---

## 작업 규칙

### 관찰 기간(4주) 중이므로
- **기능 추가는 하지 않는다.** 버그 수정과 관찰 가능성 개선만.
- 규칙을 임의로 추가·변경하지 않는다. (검증 변수가 바뀐다)
- 3회 이상 반복된 문제만 개선 대상.

### 코드 수정 시
1. **수정 전 관련 파일을 먼저 읽는다.** 추측으로 짚지 않는다.
2. `pytest tests/ -v` 통과 확인 (현재 37 tests)
3. 조용한 실패를 만들지 않는다 (원칙 3)
4. 커밋 메시지는 conventional commits + **왜 고쳤는지**를 본문에 남긴다

### 진단 도구
```bash
python -m scripts.inspect_cycle       # 최신 사이클 진단
python -m scripts.inspect_cycle 5     # 최근 5건 비교
```
`[1]`시세 `[2]`지표 `[3]`LLM·게이트 `[4]`휴면규칙 `[5]`Policy `[6]`Risk `[8]`뉴스

---

## 지금 요청할 작업

### ① 뉴스 검색 시황 기사 혼입 (7회 반복)

**증상**: 종목별 뉴스 수집 시 "코스피 6300선 회복" 같은 시황 기사가
여러 종목에 중복 인용되고, LLM이 이를 개별 종목 감성 근거로 사용한다.
(예: KB금융 당일 +0.06%인데 코스피 급락 기사를 인용해 감성 -0.7로 오판)

**원인 추정** (`brokers/news.py`):
- `QUERY_SUFFIX = "주가"` → "삼성전자 주가"로 검색하나 네이버가 느슨하게 매칭
- `sort=date`(최신순)이라 관련도를 무시 → 장중 쏟아지는 시황 기사가 상위 독식

**요청**: 종목 고유 기사를 우선하도록 개선.
단, **시황 기사를 완전히 배제하지는 말 것.**
급락장처럼 시장이 종목을 지배하는 날도 있다. 최대 1건 정도는 허용.

방향 제안 (구현은 판단에 맡김):
- 제목에 종목명이 포함된 기사 우선 정렬
- 시황 키워드(코스피/코스닥/증시/장 초반/마감/사이드카)만 있고 종목명이 없으면 후순위
- 시황성 기사 개수 제한

### ② 게이트 무효화조건 미달 (3회)

**증상**: `invalidation_condition`(20자 이상)만 유독 자주 미달.
근거·반대근거는 충실히 작성되는데 이 항목만 1~3자 차이로 떨어진다.
8/5에는 000660·105560·012330 3종목 동시 탈락.

**원인 추정** (`strategy/analysis.py`):
- 필드 설명에 few-shot 예시가 전혀 없다
- 반대근거는 "~할 수 있다" 서술문이라 자연스럽게 길어지지만,
  무효화조건은 "~하면 폐기"라는 **조건문 형식**이라 짧게 끝나기 쉽다

**요청**: 프롬프트에 예시를 추가해 충분한 길이가 나오도록.
글자 수 기준(20자)을 낮추는 방식은 지양 — 검증 강도를 유지하고 싶다.

---

## 참고

- 실현손익은 KIS 모의투자가 손익 TR을 미지원하여 **주문 로그 FIFO**로 계산한다.
- **모의투자 체결조회 제약** (실측): 일별주문체결(VTTC8001R)은 주문 단위 명세(output1)를
  주지 않고 합계(output2)만 준다. 합계는 날짜·종목·매매구분으로만 좁혀지고 **주문번호(ODNO)로는
  안 좁혀진다.** 미체결조회(VTTC8036R)는 모의투자 미지원.
  → 체결 대조 단위는 주문번호가 아니라 `(주문일, 종목, 매매구분)` 버킷이다.
  귀속이 유일하게 결정될 때만 확정하고, 아니면 `unconfirmed`로 올린다.
- 뉴스는 **NAVER API HUB**(ncloud) 사용. 개발자센터 API가 아니다.
  엔드포인트: `naverapihub.apigw.ntruss.com/search/v1/news`
  헤더: `X-NCP-APIGW-API-KEY-ID` / `X-NCP-APIGW-API-KEY`
- 테스트는 DB 없이 도는 것만 있다. DB 의존 테스트는 작성하지 않았다.