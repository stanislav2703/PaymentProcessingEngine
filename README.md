<p align="center"><img src="docs/logo.svg" width="72" alt="Логотип системы обработки платежей"></p>

# Система обработки платежей

Локальный симулятор счетов и платежей в виртуальных долларах США. Можно пополнить счёт, перевести средства, зарезервировать сумму, списать либо отменить резерв и оформить возврат. Каждую проведённую операцию можно открыть в консоли и сверить по двум бухгалтерским проводкам.

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB) ![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-4169E1) ![React 19](https://img.shields.io/badge/React-19-149ECA)

[Запуск](#быстрый-старт) · [Демонстрация](#два-списания-с-одного-счёта) · [Консоль](#консоль) · [API](docs/api.md) · [Проверки](#проверки)

## Два списания с одного счёта

На счёте 1 000 USD. Два клиента одновременно пытаются перевести по 800 USD. Один перевод проходит, другой получает `409 insufficient_funds`. После обоих запросов на счёте остаётся 200 USD, а сверка бухгалтерского журнала проходит. Какой запрос выполнится первым, зависит от того, кто первым захватит блокировку счёта.

```bash
cd backend
uv run pytest tests/concurrency/test_races.py::test_two_withdrawals -q
```

В [коде блокировки](backend/app/ledger.py) два запроса к PostgreSQL. Первый блокирует строки счетов по UUID. Второй читает проекции остатков уже после ожидания. При `READ COMMITTED` у второго запроса новый снимок, поэтому он увидит списание, которое успело зафиксироваться за время ожидания.

Есть и [тест взаимной блокировки](backend/tests/integration/test_failures.py). Два соединения намеренно захватывают счета в противоположном порядке. PostgreSQL прерывает одну транзакцию, а обработчик повторяет её целиком. Тест проверяет одну повторную попытку и два успешных результата. [Порядок блокировок и его обоснование](docs/adr/006.md)

## Быстрый старт

Нужен Docker Compose. Для Windows 11 подойдёт Docker Desktop в режиме контейнеров Linux.

```bash
cp .env.example .env
# Заполните POSTGRES_PASSWORD, APP_DB_PASSWORD и DEMO_PASSWORD.
docker compose up --build
```

В PowerShell используйте `Copy-Item .env.example .env`. Для паролей базы используйте латинские буквы и цифры. Пароль демопользователя должен содержать от 12 символов.

Сервис `migrate` применяет миграции. Если задан `DEMO_PASSWORD`, сервис создаёт пользователя `demo`, два демонстрационных счёта и пополняет счёт плательщика на 1 000 виртуальных USD. Повторный запуск сохраняет одно начальное пополнение.

[Консоль](http://localhost:8787/) · [Swagger](http://localhost:8787/docs) · [OpenAPI](http://localhost:8787/openapi.json) · [Проверка готовности](http://localhost:8787/health/ready)

Для остановки выполните `docker compose down`.

## Консоль

В разделе «Счета» видны доступные и зарезервированные средства. В «Операциях» можно открыть платёж, посмотреть дебет и кредит, запустить сверку. Перед проведением консоль показывает параметры операции и запрашивает подтверждение.

![Список счетов с остатками](docs/screenshots/accounts.png)

[Демонстрация интерфейса (GIF)](docs/screenshots/console-tour.gif) · [Другие снимки и воспроизведение](docs/screenshots/README.md)

## Устройство

FastAPI обслуживает HTTP, React показывает результаты. PostgreSQL хранит сессии, проводки, остатки и ответы на повторные запросы. В денежных расчётах используются целые центы. Триггер обновляет остаток при записи проводки, а отложенное ограничение проверяет, что дебет и кредит равны. Если запрос с тем же ключом приходит после потери ответа, сервер возвращает сохранённый результат. [Модель учёта](docs/architecture/financial-model.md) · [Идемпотентность](docs/adr/008.md)

[Архитектура](docs/architecture/overview.md) · [Схема базы](docs/architecture/database.md) · [Жизненный цикл платежа](docs/architecture/payment-lifecycle.md) · [Решения](docs/adr/) · [Примеры API с curl](docs/api.md#локальный-пример-с-curl)

## Проверки

Интеграционные тесты используют PostgreSQL 17. По умолчанию Testcontainers запускает отдельный экземпляр. С `TEST_DATABASE_URL` можно использовать выделенную пустую тестовую базу. Тесты очищают таблицы между сценариями.

```bash
cd backend
uv sync --locked --no-install-project
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest
cd ../frontend
npm ci
npm run lint
npm run typecheck
npm run format:check
npm test
npm run build
npx playwright install chromium
# Для сквозного теста запустите Compose и передайте DEMO_PASSWORD.
npm run e2e
```

[Сценарии через API](docs/api.md#демонстрационные-сценарии) · [Проверки GitHub Actions](.github/workflows/ci.yml) · [Этапы разработки](ROADMAP.md)

## Производительность

На локальном стенде со 100 виртуальными пользователями независимые счета дали 57,82 запроса в секунду, общий счёт — 38,53. Сверка прошла после обоих прогонов. Клиент нагрузки, один сервер приложения и PostgreSQL 17.12 работали на одном компьютере. Эти замеры относятся к сборке до переноса проверки результата команды внутрь транзакции. [Конфигурация, задержки и сырые результаты шести прогонов](benchmarks/README.md)

## Ограничения

В проекте одна виртуальная валюта. Банковских интеграций, реальных карт, обмена валют и обработки споров нет. Списание проводится на всю сумму резерва. Возврат финансируется из доступного остатка получателя. При нехватке средств он отклоняется. Сверка сообщает о расхождениях, исправления оформляются отдельными операциями.

<details>
<summary>Схемы приложения и транзакций</summary>

```mermaid
flowchart LR
    Console[React] --> API[FastAPI]
    API --> Auth[Вход и сессии]
    API --> Ops[Счета, переводы и платежи]
    API --> Checks[Сверка]
    Ops --> Guard[Идемпотентность]
    Ops --> Ledger[Бухгалтерский журнал]
    Ops --> Audit[Аудит]
    Auth --> DB[(PostgreSQL 17)]
    Guard --> DB
    Ledger --> DB
    Audit --> DB
    Checks --> DB
```

```mermaid
erDiagram
    USERS ||--o{ SESSIONS : "открывает"
    USERS ||--o{ ACCOUNTS : "владеет"
    USERS ||--o{ IDEMPOTENCY_KEYS : "использует"
    USERS ||--o{ AUDIT_LOGS : "выполняет"
    ACCOUNTS ||--|| ACCOUNT_BALANCES : "имеет остатки"
    ACCOUNTS ||--o{ LEDGER_ACCOUNTS : "связан со счетами учёта"
    ACCOUNTS ||--o{ PAYMENTS : "участвует в платежах"
    PAYMENTS ||--o{ REFUNDS : "имеет возвраты"
    PAYMENTS ||--o{ LEDGER_TRANSACTIONS : "связан с операциями"
    LEDGER_TRANSACTIONS ||--|{ LEDGER_ENTRIES : "содержит проводки"
    LEDGER_ACCOUNTS ||--o{ LEDGER_ENTRIES : "содержит записи"
```

```mermaid
stateDiagram-v2
    state "Авторизован" as authorized
    state "Списан" as captured
    state "Отменён" as canceled
    state "Возвращён частично" as partially_refunded
    state "Возвращён полностью" as refunded
    [*] --> authorized
    authorized --> captured
    authorized --> canceled
    captured --> partially_refunded
    captured --> refunded
    partially_refunded --> partially_refunded
    partially_refunded --> refunded
    canceled --> [*]
    refunded --> [*]
```

### Конкурентный перевод

```mermaid
sequenceDiagram
    participant A as Запрос A
    participant DB as PostgreSQL
    participant B as Запрос B
    A->>DB: FOR UPDATE счёта
    B->>DB: FOR UPDATE того же счёта
    DB-->>A: Доступно 1000 USD
    A->>DB: Проводки на 800 USD и фиксация транзакции
    DB-->>B: Доступно 200 USD
    B->>DB: Откат из-за нехватки средств
```


### Конкурентный запрос с тем же ключом

```mermaid
sequenceDiagram
    participant A as Запрос A
    participant DB as PostgreSQL
    participant B as Запрос B
    A->>DB: INSERT ключа, проведение операции
    B->>DB: INSERT того же ключа, ожидание
    A->>DB: Результат и фиксация транзакции
    DB-->>B: Конфликт уникальности
    B->>DB: Прочитать отпечаток запроса и ответ
    DB-->>B: Сохранённый ответ или HTTP 409
```

</details>

[Лицензия MIT](LICENSE)
