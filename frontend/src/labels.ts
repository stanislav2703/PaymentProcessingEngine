export const statusLabels: Partial<Record<string, string>> = {
  active: "Активен",
  frozen: "Заморожен",
  closed: "Закрыт",
  posted: "Проведена",
  authorized: "Авторизован",
  captured: "Списан",
  canceled: "Отменён",
  partially_refunded: "Частично возвращён",
  refunded: "Возвращён",
  balanced: "Проводки сбалансированы",
  imbalance: "Проводки не сбалансированы",
  passed: "Сверка пройдена",
  issues_detected: "Найдены расхождения",
};

export const operationLabels: Partial<Record<string, string>> = {
  deposit: "Пополнение",
  transfer: "Перевод",
  authorize: "Авторизация",
  capture: "Списание",
  cancel: "Отмена",
  refund: "Возврат",
};

export const balanceLabels: Partial<Record<string, string>> = {
  available: "Доступный",
  reserved: "В резерве",
  merchant: "Доступный у продавца",
  treasury: "Казначейство",
};

export const issueLabels: Partial<Record<string, string>> = {
  ledger_balance: "Несбалансированная проводка",
  ledger_posting: "Неверные бухгалтерские счета",
  balance_projection: "Остаток не совпадает с проводками",
  reservation: "Резерв не совпадает с авторизованными платежами",
  payment_state: "Состояние платежа не совпадает с проводками",
  payment_posting: "Неверная проводка по платежу",
  refund_posting: "Неверная проводка по возврату",
};
