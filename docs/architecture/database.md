# Схема PostgreSQL

```mermaid
erDiagram
  USERS ||--o{ SESSIONS : authenticates
  USERS ||--o{ ACCOUNTS : owns
  USERS ||--o{ IDEMPOTENCY_KEYS : scopes
  ACCOUNTS ||--|| ACCOUNT_BALANCES : projects
  ACCOUNTS ||--o{ LEDGER_ACCOUNTS : subdivides
  LEDGER_ACCOUNTS ||--o{ LEDGER_ENTRIES : receives
  LEDGER_TRANSACTIONS ||--|{ LEDGER_ENTRIES : posts
  ACCOUNTS ||--o{ PAYMENTS : participates
  PAYMENTS ||--o{ REFUNDS : accumulates
  PAYMENTS ||--o{ LEDGER_TRANSACTIONS : explains
  USERS ||--o{ AUDIT_LOGS : acts
```

Идентификаторы UUID, временные отметки TIMESTAMPTZ, денежные поля BIGINT. Финансовые ссылки используют запрет каскадного удаления. Миграции выполняются отдельным пользователем. Runtime получает ограниченные права.
