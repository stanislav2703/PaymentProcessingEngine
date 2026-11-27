from sqlalchemy import (
    UUID,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

MAX_CENTS = 2**63 - 1
metadata = MetaData()


def identifier() -> Column[object]:
    return Column("id", UUID, primary_key=True, server_default=text("gen_random_uuid()"))


def created() -> Column[object]:
    return Column(
        "created_at", DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


users = Table(
    "users",
    metadata,
    identifier(),
    created(),
    Column("username", String(80), nullable=False, unique=True),
    Column("password_hash", Text, nullable=False),
    Column("role", String(10), nullable=False),
    CheckConstraint("role IN ('admin','operator')", name="ck_users_role"),
)
sessions = Table(
    "sessions",
    metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("csrf", String(64), nullable=False),
    Column("user_id", ForeignKey("users.id"), nullable=False, index=True),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)
accounts = Table(
    "accounts",
    metadata,
    identifier(),
    created(),
    Column("owner_id", ForeignKey("users.id"), nullable=False, index=True),
    Column("name", String(100), nullable=False),
    Column("identifier", String(40), nullable=False, unique=True),
    Column("currency", String(3), nullable=False, server_default="USD"),
    Column("status", String(10), nullable=False, server_default="active"),
    Column("is_merchant", Boolean, nullable=False, server_default=text("false")),
    CheckConstraint("currency = 'USD'", name="ck_accounts_currency"),
    CheckConstraint("status IN ('active','frozen','closed')", name="ck_accounts_status"),
)
balances = Table(
    "account_balances",
    metadata,
    Column("account_id", ForeignKey("accounts.id"), primary_key=True),
    Column("available", BigInteger, nullable=False, server_default="0"),
    Column("reserved", BigInteger, nullable=False, server_default="0"),
    CheckConstraint(
        f"available >= 0 AND reserved >= 0 AND available <= {MAX_CENTS} - reserved",
        name="ck_balance_bounds",
    ),
)
ledger_accounts = Table(
    "ledger_accounts",
    metadata,
    identifier(),
    Column("account_id", ForeignKey("accounts.id")),
    Column("kind", String(12), nullable=False),
    CheckConstraint(
        "(kind = 'treasury' AND account_id IS NULL) OR "
        "(kind IN ('available','merchant','reserved') AND account_id IS NOT NULL)",
        name="ck_ledger_account_kind",
    ),
)
Index(
    "uq_ledger_available",
    ledger_accounts.c.account_id,
    unique=True,
    postgresql_where=text("kind IN ('available','merchant')"),
)
Index(
    "uq_ledger_reserved",
    ledger_accounts.c.account_id,
    unique=True,
    postgresql_where=text("kind = 'reserved'"),
)
Index(
    "uq_ledger_treasury",
    ledger_accounts.c.kind,
    unique=True,
    postgresql_where=text("account_id IS NULL"),
)
payments = Table(
    "payments",
    metadata,
    identifier(),
    created(),
    Column("source_id", ForeignKey("accounts.id"), nullable=False, index=True),
    Column("destination_id", ForeignKey("accounts.id"), nullable=False, index=True),
    Column("amount", BigInteger, nullable=False),
    Column("refunded", BigInteger, nullable=False, server_default="0"),
    Column("status", String(20), nullable=False),
    Column("description", String(240), nullable=False),
    CheckConstraint("source_id <> destination_id AND amount > 0", name="ck_payment_terms"),
    CheckConstraint(
        "(status IN ('authorized','captured','canceled') AND refunded = 0) OR "
        "(status = 'partially_refunded' AND refunded > 0 AND refunded < amount) OR "
        "(status = 'refunded' AND refunded = amount)",
        name="ck_payment_state",
    ),
)
transactions = Table(
    "ledger_transactions",
    metadata,
    identifier(),
    created(),
    Column("kind", String(16), nullable=False),
    Column("amount", BigInteger, nullable=False),
    Column("source_id", ForeignKey("accounts.id"), index=True),
    Column("destination_id", ForeignKey("accounts.id"), nullable=False, index=True),
    Column("payment_id", ForeignKey("payments.id"), index=True),
    Column("description", String(240), nullable=False),
    Column("sealed", Boolean, nullable=False, server_default=text("false")),
    CheckConstraint(
        "amount > 0 AND kind IN ('deposit','transfer','authorize','capture','cancel','refund')",
        name="ck_transaction_kind_amount",
    ),
    CheckConstraint(
        "(kind = 'deposit') = (source_id IS NULL) AND "
        "(kind IN ('deposit','transfer')) = (payment_id IS NULL)",
        name="ck_transaction_links",
    ),
)
Index("ix_transactions_created", transactions.c.created_at, transactions.c.id)
Index(
    "uq_payment_action",
    transactions.c.payment_id,
    transactions.c.kind,
    unique=True,
    postgresql_where=text("payment_id IS NOT NULL AND kind <> 'refund'"),
)
entries = Table(
    "ledger_entries",
    metadata,
    identifier(),
    Column("transaction_id", ForeignKey("ledger_transactions.id"), nullable=False, index=True),
    Column("ledger_account_id", ForeignKey("ledger_accounts.id"), nullable=False, index=True),
    Column("side", String(6), nullable=False),
    Column("amount", BigInteger, nullable=False),
    CheckConstraint("side IN ('debit','credit') AND amount > 0", name="ck_entry"),
)
refunds = Table(
    "refunds",
    metadata,
    identifier(),
    created(),
    Column("payment_id", ForeignKey("payments.id"), nullable=False, index=True),
    Column("transaction_id", ForeignKey("ledger_transactions.id"), nullable=False, unique=True),
    Column("amount", BigInteger, nullable=False),
    CheckConstraint("amount > 0", name="ck_refund_amount"),
)
keys = Table(
    "idempotency_keys",
    metadata,
    created(),
    Column("principal_id", ForeignKey("users.id"), primary_key=True),
    Column("scope", String(32), primary_key=True),
    Column("key", String(128), primary_key=True),
    Column("fingerprint", String(64), nullable=False),
    Column("response_status", BigInteger),
    Column("body", JSONB),
)
audit = Table(
    "audit_logs",
    metadata,
    identifier(),
    created(),
    Column("principal_id", ForeignKey("users.id"), nullable=False, index=True),
    Column("operation", String(32), nullable=False),
    Column("transaction_id", ForeignKey("ledger_transactions.id"), index=True),
    Column("payment_id", ForeignKey("payments.id"), index=True),
    Column("details", JSONB, nullable=False),
    UniqueConstraint("transaction_id", name="uq_audit_transaction"),
)
