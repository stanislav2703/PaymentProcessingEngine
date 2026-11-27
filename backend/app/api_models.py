from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.domain import parse_cents


def valid_cents(value: str) -> str:
    parse_cents(value)
    return value


Cents = Annotated[
    str, Field(strict=True, pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(valid_cents)
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Input):
    username: str = Field(min_length=1, max_length=80)
    password: Annotated[str, Field(min_length=1, max_length=256)]

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class LoginResult(BaseModel):
    username: str
    role: str
    csrf: str


class AccountInput(Input):
    name: str = Field(min_length=1, max_length=100)
    identifier: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,39}$")
    is_merchant: bool = False


class Balance(BaseModel):
    available: str
    reserved: str
    total: str


class Account(Balance):
    id: UUID
    name: str
    identifier: str
    currency: Literal["USD"]
    status: Literal["active", "frozen", "closed"]


class Amount(Input):
    amount: Cents


class Deposit(Amount):
    account_id: UUID
    description: str = Field(default="", max_length=240)


class Transfer(Amount):
    source_account_id: UUID
    destination_account_id: UUID
    description: str = Field(default="", max_length=240)


class Page[T](BaseModel):
    items: list[T]
    has_more: bool


class Transaction(BaseModel):
    id: UUID
    kind: str
    amount: str
    source_id: UUID | None
    destination_id: UUID
    payment_id: UUID | None
    description: str
    created_at: datetime
    status: Literal["posted"] = "posted"


class Payment(BaseModel):
    id: UUID
    source_id: UUID
    destination_id: UUID
    amount: str
    refunded: str
    status: str
    description: str
    created_at: datetime


class Entry(BaseModel):
    id: UUID
    account_id: UUID | None
    account_name: str
    bucket: str
    side: Literal["debit", "credit"]
    amount: str


class AuditEvent(BaseModel):
    operation: str
    created_at: datetime
    details: dict[str, str]


class PaymentDetails(Payment):
    history: list[AuditEvent]


class Refund(BaseModel):
    id: UUID
    transaction_id: UUID
    amount: str
    created_at: datetime


class Mutation(BaseModel):
    transaction_id: UUID
    amount: str
    payment_id: UUID | None = None
    status: str | None = None
    refunded: str | None = None
    refund_id: UUID | None = None


class AccountStatus(BaseModel):
    id: UUID
    status: str


class Issue(BaseModel):
    id: UUID
    code: str


class Reconciliation(BaseModel):
    status: Literal["passed", "issues_detected"]
    checked_accounts: int
    checked_transactions: int
    detected_issues: list[Issue]
    duration_ms: float
    checked_at: datetime


class Diagnostics(BaseModel):
    numbackends: int
    xact_commit: int
    xact_rollback: int
    deadlocks: int
    lock_waiters: int
    longest_lock_wait_seconds: float
    posted_transactions: int
