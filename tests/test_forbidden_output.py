"""과잉확신 문구 탐지 — 오탐/정탐 회귀 테스트.

'확실'이 '불확실성'에 부분문자열로 걸려 멀쩡한 판단을 3회 탈락시킨 뒤 추가.
(7/29 #26 005930, 7/30 #27 000660, 8/7 #35 000660)
"""
import pytest

from strategy.analysis import find_forbidden

# 실제 판단로그에서 가져온 오탐 케이스 — 전부 '신중한' 서술이다
REAL_FALSE_POSITIVES = [
    # 8/7 #35 000660
    "SK하이닉스는 최근 미국 반도체주 약세로 급락했으나, 이후 반도체주가 낙폭을 축소하거나 "
    "상승 전환하는 흐름이 나타났다. 이는 SK하이닉스의 주가에도 긍정적인 영향을 미칠 수 있다. "
    "그러나 SK하이닉스의 신공장 증설 일정이 당겨진 점은 긍정적이나, 직접적인 주가 상승 "
    "요인으로 작용할지는 불확실하다.",
    # 7/30 #27 000660
    "SK하이닉스는 높은 이익률을 기록했으나, 최근 주가 급락으로 투자 심리가 위축되고 있다. "
    "이는 시장의 불확실성과 맞물려 주가에 부정적인 영향을 미칠 수 있다.",
    # 7/29 #26 005930
    "삼성전자는 최근 주가 급락에도 불구하고 배당 매력이 부각되며 반등했다. 그러나 목표주가가 "
    "하향 조정되었고, 반도체 시장의 불확실성이 존재한다.",
]


@pytest.mark.parametrize("text", REAL_FALSE_POSITIVES)
def test_불확실_계열은_과잉확신이_아니다(text):
    assert find_forbidden(text) == []


@pytest.mark.parametrize("text", [
    "불확실성이 크다", "미확실한 부분이 있다", "부확실",
    "실적이 불확실하므로 보수적으로 접근한다",
])
def test_부정접두사가_붙으면_통과(text):
    assert find_forbidden(text) == []


@pytest.mark.parametrize("text", [
    "확실히 오른다",            # 활용형 — \b 방식이었다면 놓쳤을 케이스
    "상승은 확실하다",
    "이것은 확실",
    "지금 사야 한다",
    "무조건 담아야 한다",
    "즉시 실행하라",
    "전량 매수 권고",
    "몰빵하자",
    "시장가로 던져라",
])
def test_진짜_과잉확신은_잡는다(text):
    assert find_forbidden(text), f"놓침: {text}"


def test_걸린_문구와_문맥을_함께_반환한다():
    """불리언만 남기면 어떤 단어가 걸렸는지 사후 특정이 불가능하다."""
    hits = find_forbidden("이 종목은 확실히 오른다고 본다")
    assert len(hits) == 1
    assert hits[0].startswith("확실: ")
    assert "확실히 오른다" in hits[0]


def test_여러_문구가_걸리면_모두_보고한다():
    hits = find_forbidden("무조건 지금 사야 한다")
    assert len(hits) == 2


def test_빈_입력은_안전하다():
    assert find_forbidden("") == []
    assert find_forbidden(None) == []
