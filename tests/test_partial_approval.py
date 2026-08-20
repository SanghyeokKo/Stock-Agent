"""부분 승인 — 사람이 조정한 승인 수량 검증 (DB/네트워크 불필요).

승인 화면에서 수량을 줄여 일부만 주문할 수 있다. 이 검증이 뚫리면
Risk 계층이 통과시킨 적 없는 수량이 브로커로 나간다.
"""
import pytest

from execution.order_executor import QtyOverrideError, resolve_approved_qty


def test_none_means_full_quantity():
    """조정하지 않으면 제안 수량 그대로 — 기존 승인 동작이 바뀌면 안 된다."""
    assert resolve_approved_qty(176, None) == 176


def test_reduced_quantity_allowed():
    assert resolve_approved_qty(176, 88) == 88


def test_same_quantity_allowed():
    assert resolve_approved_qty(176, 176) == 176


def test_one_share_allowed():
    assert resolve_approved_qty(176, 1) == 1


def test_increase_rejected():
    """증량 금지 — Risk 검증은 제안 수량 기준으로만 통과했다."""
    with pytest.raises(QtyOverrideError) as e:
        resolve_approved_qty(176, 177)
    assert "초과" in str(e.value)


def test_zero_rejected_with_reject_hint():
    """0주는 거부와 같다. 승인 경로로 흘리면 거부 사유·통계가 사라진다."""
    with pytest.raises(QtyOverrideError) as e:
        resolve_approved_qty(176, 0)
    assert "거부" in str(e.value)


def test_negative_rejected():
    with pytest.raises(QtyOverrideError):
        resolve_approved_qty(176, -10)


@pytest.mark.parametrize("bad", [88.5, "88", None if False else True, [88]])
def test_non_integer_rejected(bad):
    """실수·문자열·bool은 거부. bool은 int의 하위형이라 따로 막아야 한다."""
    with pytest.raises(QtyOverrideError):
        resolve_approved_qty(176, bad)


def test_qty_override_error_is_execution_error():
    """API가 ExecutionError만 잡아도 새 예외가 새어나가지 않도록."""
    from execution.order_executor import ExecutionError
    assert issubclass(QtyOverrideError, ExecutionError)
