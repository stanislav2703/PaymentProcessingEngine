# Архитектура

Модульный монолит с HTTP-границей. PostgreSQL хранит сессии, счета, операции, аудит и результаты повторных запросов. Все экземпляры сервера используют одинаковый протокол транзакций.

```mermaid
flowchart LR
  React --> API[FastAPI]
  API --> Auth[Вход и сессии]
  API --> Operations[Счета, переводы и платежи]
  Operations --> Idempotency[Идемпотентность]
  Operations --> Ledger[Бухгалтерский журнал]
  Operations --> Audit[Аудит]
  API --> Reconciliation[Сверка]
  Auth --> PostgreSQL
  Ledger --> PostgreSQL
  Idempotency --> PostgreSQL
  Audit --> PostgreSQL
  Reconciliation --> PostgreSQL
```
