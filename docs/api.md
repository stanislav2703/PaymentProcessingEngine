# HTTP API

Версия `/api/v1`. Схема OpenAPI доступна на `/openapi.json`, Swagger UI на `/docs`. Получение сессии требует заголовок `Origin`, равный APP_ORIGIN. Его же и `X-CSRF-Token` нужно отправлять во всех остальных POST. Для операций, меняющих финансовое состояние, требуется `Idempotency-Key`.

Суммы в JSON передаются строками целых центов. Списки возвращают `items` и `has_more`. Используйте `limit` от 1 до 100 и `offset` от 0 до 100000. Для истории можно фильтровать `kind`, `account_id`, `start` и `end` с часовым поясом. Конец интервала исключается. Фильтр статуса истории принимает `posted`.

| Группа | Маршруты относительно /api/v1 |
| --- | --- |
| Сессии | POST /auth/login, POST /auth/logout, GET /auth/me |
| Счета | GET/POST /accounts, GET /accounts/{id}, GET /accounts/{id}/balance, GET /accounts/{id}/transactions, POST /accounts/{id}/freeze, POST /accounts/{id}/unfreeze |
| Проведение | POST /deposits, POST /transfers |
| Платежи | GET/POST /payments, GET /payments/{id}, POST /payments/{id}/capture, POST /payments/{id}/cancel, GET/POST /payments/{id}/refunds |
| Ledger | GET /transactions, GET /transactions/{id}, GET /transactions/{id}/entries |
| Сверка и диагностика | POST /reconciliation/run, GET /system/diagnostics |

Операторы видят собственные счета и операции с их участием. Исходящий перевод, авторизацию и cancel инициирует владелец счёта плательщика. Capture и refund выполняет владелец счёта получателя. Администратор может выполнять эти действия для всех демонстрационных счетов, а также пополнять, замораживать, размораживать и запускать сверку.

Успешный перевод возвращает HTTP 201 и идентификатор проведённой операции.

```json
{"transaction_id":"d766e1c3-e479-4a6b-adbf-241e3a040b9b","amount":"1050"}
```

Недостаточный остаток возвращает HTTP 409 с идентификатором запроса. Тот же идентификатор будет в заголовке `X-Request-ID`.

```json
{"error":{"code":"insufficient_funds","message":"На счёте недостаточно средств.","request_id":"f73557343cd44adc8d400cf5fa52f387"}}
```

| HTTP | Сценарий |
| --- | --- |
| 401 | Действующая сессия отсутствует |
| 403 | Требуется другая роль, недопустимый Origin или CSRF |
| 404 | Ресурс отсутствует или недоступен пользователю |
| 409 | Недостаточно средств, превышен лимит, переход запрещён или отличаются параметры ключа |
| 413 | Размер запроса превышает 16 KiB |
| 422 | Невалидные параметры, отсутствует обязательный заголовок или выбран один счёт дважды |
| 503 | Сервис временно не может работать с базой |

У зафиксированного повтора есть заголовок `Idempotency-Replayed: true`. Область ключа, обработка бизнес-отказов и повторы описаны в [контракте идемпотентности](architecture/idempotency.md).

## Локальный пример с curl

Примеры рассчитаны на Bash с `curl` и `jq`. Экспортируйте `DEMO_PASSWORD` из локального окружения. UUID счетов берутся из ответов API.

```bash
ORIGIN=http://localhost:8787
API=$ORIGIN/api/v1
COOKIE=$(mktemp)
trap 'rm -f "$COOKIE"' EXIT

CSRF=$(jq -n --arg user "${DEMO_USERNAME:-demo}" --arg password "$DEMO_PASSWORD" \
  '{username:$user,password:$password}' |
  curl -fsS -c "$COOKIE" -H "Origin: $ORIGIN" -H 'Content-Type: application/json' \
    --data-binary @- "$API/auth/login" | jq -er .csrf)
STAMP=$(date +%s)
post() {
  curl -fsS -b "$COOKIE" -X POST -H "Origin: $ORIGIN" -H "X-CSRF-Token: $CSRF" \
    -H "Idempotency-Key: $2" -H 'Content-Type: application/json' \
    --data "$3" "$API/$1"
}
PAYER=$(post accounts "payer-$STAMP" "{\"name\":\"Плательщик\",\"identifier\":\"payer-$STAMP\"}" | jq -er .id)
MERCHANT=$(post accounts "merchant-$STAMP" "{\"name\":\"Продавец\",\"identifier\":\"merchant-$STAMP\",\"is_merchant\":true}" | jq -er .id)
post deposits "deposit-$STAMP" "{\"account_id\":\"$PAYER\",\"amount\":\"100000\"}"
MOVE="{\"source_account_id\":\"$PAYER\",\"destination_account_id\":\"$MERCHANT\",\"amount\":\"1000\"}"
post transfers "transfer-$STAMP" "$MOVE"
post transfers "transfer-$STAMP" "$MOVE"
PAYMENT=$(post payments "auth-$STAMP" "{\"source_account_id\":\"$PAYER\",\"destination_account_id\":\"$MERCHANT\",\"amount\":\"30000\"}" | jq -er .payment_id)
post "payments/$PAYMENT/capture" "capture-$STAMP" '{}'
post "payments/$PAYMENT/refunds" "refund-$STAMP" '{"amount":"10000"}'
post reconciliation/run "check-$STAMP" '{}'
```

## Демонстрационные сценарии

Запустите Compose и передайте `DEMO_PASSWORD` скрипту. Команды выполняются из корня проекта и создают отдельные счета для каждого прогона.

```bash
uv run --project backend python demo/demo.py lifecycle
uv run --project backend python demo/demo.py race
uv run --project backend python demo/demo.py storm
uv run --project backend python demo/demo.py reconcile
```

`lifecycle` проходит авторизацию, списание и два возврата. `race` отправляет два списания с одного счёта. `storm` повторяет один перевод с общим ключом. `reconcile` проверяет журнал и остатки на стенде.
