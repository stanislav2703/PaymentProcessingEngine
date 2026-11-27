import pytest

from app.domain import POSTINGS, BusinessError, parse_cents, transition, validate_balance
from app.schema import MAX_CENTS


@pytest.mark.parametrize("value", ["0", "00", "1.2", "-1", "1e3", "１", str(MAX_CENTS + 1)])
def test_reject_invalid_money(value: str) -> None:
    with pytest.raises(ValueError):
        parse_cents(value)


def test_integer_money_range() -> None:
    assert parse_cents(str(MAX_CENTS)) == MAX_CENTS
    validate_balance(MAX_CENTS - 1, 1)
    with pytest.raises(BusinessError, match="допустимый предел"):
        validate_balance(MAX_CENTS, 1)
    with pytest.raises(BusinessError, match="недостаточно средств"):
        validate_balance(0, -1)


def test_debit_credit_sources() -> None:
    assert POSTINGS["deposit"][0].bucket == "treasury"
    assert tuple(leg.bucket for leg in POSTINGS["authorize"]) == ("available", "reserved")
    assert tuple(leg.bucket for leg in POSTINGS["capture"]) == ("reserved", "available")


def test_state_transitions() -> None:
    assert transition("authorized", "capture", 100, 0) == "captured"
    assert transition("authorized", "cancel", 100, 0) == "canceled"
    assert transition("captured", "refund", 100, 0, 25) == "partially_refunded"
    assert transition("partially_refunded", "refund", 100, 25, 75) == "refunded"
    for status in ("refunded", "canceled"):
        with pytest.raises(BusinessError, match="недоступна"):
            transition(status, "refund", 100, 100, 1)
    with pytest.raises(BusinessError, match="превышает"):
        transition("partially_refunded", "refund", 100, 25, 76)
