# Жизненный цикл платежа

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

Списание проводится на весь резерв. Возврат оформляется отдельной компенсирующей проводкой. Платёж блокируется до проверки лимита и обновления суммы возвратов.
