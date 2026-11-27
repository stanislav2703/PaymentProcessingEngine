from dataclasses import dataclass
from typing import Literal

from app.schema import MAX_CENTS

Kind = Literal["deposit", "transfer", "authorize", "capture", "cancel", "refund"]
Bucket = Literal["treasury", "available", "reserved"]


class BusinessError(Exception):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class Posting:
    party: Literal["source", "destination", "system"]
    bucket: Bucket


POSTINGS: dict[Kind, tuple[Posting, Posting]] = {
    "deposit": (Posting("system", "treasury"), Posting("destination", "available")),
    "transfer": (Posting("source", "available"), Posting("destination", "available")),
    "authorize": (Posting("source", "available"), Posting("source", "reserved")),
    "capture": (Posting("source", "reserved"), Posting("destination", "available")),
    "cancel": (Posting("source", "reserved"), Posting("source", "available")),
    "refund": (Posting("source", "available"), Posting("destination", "available")),
}


def parse_cents(value: str) -> int:
    if not 1 <= len(value) <= 19 or not value.isascii() or not value.isdecimal():
        raise ValueError("Укажите положительное целое число центов.")
    amount = int(value)
    if value[0] == "0" or amount > MAX_CENTS:
        raise ValueError("Сумма должна быть положительной и входить в допустимый диапазон.")
    return amount


def transition(status: str, action: str, amount: int, refunded: int, refund: int = 0) -> str:
    if status == "authorized" and action in {"capture", "cancel"}:
        return {"capture": "captured", "cancel": "canceled"}[action]
    if status in {"captured", "partially_refunded"} and action == "refund":
        if not 0 < refund <= amount - refunded:
            raise BusinessError(
                "refund_limit", "Сумма возврата превышает доступный остаток для возврата."
            )
        return "refunded" if refund == amount - refunded else "partially_refunded"
    raise BusinessError("invalid_transition", "Операция недоступна для текущего состояния платежа.")


def validate_balance(available: int, reserved: int) -> None:
    if available < 0 or reserved < 0:
        raise BusinessError("insufficient_funds", "На счёте недостаточно средств.")
    if available + reserved > MAX_CENTS:
        raise BusinessError("balance_limit", "Остаток на счёте превысит допустимый предел.")


def financial_kind(value: str) -> Kind:
    if value not in POSTINGS:
        raise ValueError("Unknown financial operation")
    return value
