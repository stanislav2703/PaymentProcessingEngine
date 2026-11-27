import { expect, test, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";

function authorization(page: Page) {
  return page
    .waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        new URL(response.url()).pathname === "/api/v1/payments" &&
        response.status() === 201,
    )
    .then(async (response) => (await response.json()).transaction_id as string);
}

async function confirm(page: Page, notice: string, inspectError = false) {
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Проверить", exact: true }).click();
  await dialog
    .getByRole("button", { name: "Подтвердить", exact: true })
    .click();
  if (inspectError) {
    await expect(dialog.getByRole("alert")).toContainText(notice);
    await dialog.getByRole("button", { name: "Закрыть диалог" }).click();
  } else {
    await expect(
      page.getByRole("status").filter({ hasText: notice }),
    ).toBeVisible();
    await expect(dialog).toHaveCount(0);
  }
}

test("оператор проводит платёж и проверяет остатки и проводки", async ({
  page,
}) => {
  const name = process.env.DEMO_USERNAME ?? "demo";
  const password = process.env.DEMO_PASSWORD;
  if (!password)
    throw new Error("Укажите пароль демопользователя в DEMO_PASSWORD.");
  const shots = process.env.PPE_SCREENSHOTS;
  if (shots) await mkdir(shots, { recursive: true });
  const screenshot = async (file: string) => {
    if (shots) {
      const dismiss = page.getByRole("button", {
        name: "Закрыть уведомление",
      });
      if (await dismiss.isVisible()) await dismiss.click();
      await page.screenshot({
        path: shots + "/" + file + ".png",
        animations: "disabled",
        fullPage: true,
      });
    }
  };
  const suffix = String(Date.now()).slice(-7);
  const payer = "Плательщик " + suffix,
    merchant = "Продавец " + suffix;
  await page.goto("/");
  await page.getByLabel("Имя пользователя").fill(name);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти" }).click();
  await expect(
    page.getByRole("heading", { name: "Счета", exact: true }),
  ).toBeVisible();
  for (const [account, identifier] of [
    [payer, "payer"],
    [merchant, "merchant"],
  ]) {
    await page.getByRole("button", { name: "Создать счёт" }).click();
    await page.getByLabel("Название счёта").fill(account);
    await page.getByLabel("Идентификатор").fill(identifier + "-" + suffix);
    if (account === merchant) await page.getByLabel("Счёт продавца").check();
    await confirm(page, "Счёт создан.");
  }
  await page.getByLabel("Действия со счётом " + payer).click();
  await page.getByRole("button", { name: "Пополнить", exact: true }).click();
  await page.getByLabel("Сумма (USD)").fill("1000");
  await confirm(page, "Счёт пополнен.");
  await expect(page.getByRole("row").filter({ hasText: payer })).toContainText(
    "1 000,00 $",
  );
  await screenshot("accounts");

  await page
    .getByRole("button", { name: "Создать платёж", exact: true })
    .click();
  await page
    .getByLabel("Счёт отправителя")
    .selectOption({ label: payer + " · payer-" + suffix });
  await page
    .getByLabel("Счёт получателя")
    .selectOption({ label: merchant + " · merchant-" + suffix });
  await page.getByLabel("Сумма (USD)").fill("300");
  const firstAuthorization = authorization(page);
  await confirm(page, "Платёж авторизован.");
  const firstId = await firstAuthorization;
  await expect(page.getByRole("row").filter({ hasText: payer })).toContainText(
    "700,00 $",
  );
  await expect(page.getByRole("row").filter({ hasText: payer })).toContainText(
    "300,00 $",
  );
  await page.getByRole("link", { name: "Операции", exact: true }).click();
  await page.getByLabel("Фильтр по счёту").selectOption({ label: payer });
  const firstTransaction = page.getByRole("link", {
    name: "Открыть операцию " + firstId,
  });
  await expect(firstTransaction).toBeVisible();
  await screenshot("transactions");
  await firstTransaction.click();
  await expect(
    page.getByRole("heading", { name: "Данные платежа" }),
  ).toBeVisible();
  await screenshot("payment-details");
  await page.getByRole("button", { name: "Подтвердить списание" }).click();
  await confirm(page, "Средства списаны.");
  for (const amount of ["100", "200"]) {
    await page.getByRole("button", { name: "Оформить возврат" }).click();
    await page.getByLabel("Сумма (USD)").fill(amount);
    await confirm(page, "Возврат проведён.");
  }
  await expect(page.locator(".status-refunded")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Двойная бухгалтерская запись" }),
  ).toBeVisible();
  await expect(
    page.getByText("Проводки сбалансированы", { exact: true }),
  ).toBeVisible();
  await screenshot("ledger");

  await page.getByRole("link", { name: "Счета", exact: true }).click();
  await page.getByLabel("Действия со счётом " + payer).click();
  await page.getByRole("button", { name: "Перевести", exact: true }).click();
  await page
    .getByLabel("Счёт получателя")
    .selectOption({ label: merchant + " · merchant-" + suffix });
  await page.getByLabel("Сумма (USD)").fill("2000");
  await confirm(page, "недостаточно средств", true);
  await page.getByLabel("Действия со счётом " + payer).click();
  await page.getByRole("button", { name: "Перевести", exact: true }).click();
  await page
    .getByLabel("Счёт получателя")
    .selectOption({ label: merchant + " · merchant-" + suffix });
  await page.getByLabel("Сумма (USD)").fill("10,50");
  await confirm(page, "Перевод проведён.");

  await page
    .getByRole("button", { name: "Создать платёж", exact: true })
    .click();
  await page
    .getByLabel("Счёт отправителя")
    .selectOption({ label: payer + " · payer-" + suffix });
  await page
    .getByLabel("Счёт получателя")
    .selectOption({ label: merchant + " · merchant-" + suffix });
  await page.getByLabel("Сумма (USD)").fill("20");
  const newAuthorization = authorization(page);
  await confirm(page, "Платёж авторизован.");
  const newId = await newAuthorization;
  await page.getByRole("link", { name: "Операции", exact: true }).click();
  await page.getByRole("link", { name: "Открыть операцию " + newId }).click();
  await page.getByRole("button", { name: "Отменить платёж" }).click();
  await confirm(page, "Платёж отменён.");
  await expect(page.locator(".status-canceled")).toBeVisible();
  await page.getByRole("link", { name: "Операции", exact: true }).click();
  await page.getByRole("button", { name: "Запустить сверку" }).click();
  await expect(page.getByText("Расхождений: 0", { exact: true })).toBeVisible();
  await screenshot("reconciliation");

  await page.getByRole("link", { name: "Счета", exact: true }).click();
  await page.getByRole("table").waitFor();
  for (const width of [390, 768]) {
    await page.setViewportSize({ width, height: 844 });
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
      .toBe(width);
  }
  const dialogTrigger = page.getByRole("button", {
    name: "Создать счёт",
    exact: true,
  });
  await dialogTrigger.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(dialogTrigger).toBeFocused();
});
