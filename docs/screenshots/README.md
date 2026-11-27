# Интерфейс

Снимки русскоязычного интерфейса сделаны Playwright на локальном Compose-стенде после прохождения настоящих операций через API. GIF последовательно показывает пять снимков одного сценария.

- [Счета](accounts.png)
- [Операции](transactions.png)
- [Данные платежа](payment-details.png)
- [Двойная бухгалтерская запись](ledger.png)
- [Сверка](reconciliation.png)
- [GIF-демонстрация](console-tour.gif)

Чтобы повторить снимки, запустите Compose с демоданными и Playwright на Chromium. Передайте путь для PNG через PPE_SCREENSHOTS. Сценарий создаёт свои виртуальные счета и операции.

```bash
cd frontend
npm ci
npx playwright install chromium
PPE_SCREENSHOTS=../docs/screenshots DEMO_PASSWORD="$DEMO_PASSWORD" npm run e2e
```
