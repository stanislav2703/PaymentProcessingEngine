import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { api, type Account, type Payment, type Session } from "./api";
import { ErrorMessage, Modal } from "./components";
import { dollars, toCents } from "./money";

const kinds = {
  create: "Создать счёт",
  deposit: "Пополнить",
  transfer: "Перевести",
  authorize: "Создать платёж",
  freeze: "Заморозить счёт",
  unfreeze: "Разморозить счёт",
  capture: "Подтвердить списание",
  cancel: "Отменить платёж",
  refund: "Оформить возврат",
};
export type Operation = {
  kind: keyof typeof kinds;
  account?: Account;
  payment?: Payment;
  trigger: HTMLElement;
};

const completion: Record<Operation["kind"], string> = {
  create: "Счёт создан.",
  deposit: "Счёт пополнен.",
  transfer: "Перевод проведён.",
  authorize: "Платёж авторизован.",
  freeze: "Счёт заморожен.",
  unfreeze: "Счёт разморожен.",
  capture: "Средства списаны.",
  cancel: "Платёж отменён.",
  refund: "Возврат проведён.",
};

const formSchema = z.object({
  name: z.string().trim().max(100),
  identifier: z.string().trim().max(40),
  merchant: z.boolean(),
  amount: z.string(),
  source: z.string(),
  destination: z.string(),
  description: z.string().trim().max(240),
});
type Form = z.infer<typeof formSchema>;
type Command = { path: string; body?: object; summary: string };

export function OperationDialog({
  operation,
  accounts,
  session,
  close,
  done,
}: {
  operation: Operation;
  accounts: Account[];
  session: Session;
  close: () => void;
  done: (text: string) => void;
}) {
  const { kind, account, payment, trigger } = operation;
  const title = kinds[kind];
  const [review, setReview] = useState<Command>();
  const [issue, setIssue] = useState<string>();
  const previous = useRef<{ input: string; key: string }>(null);
  const client = useQueryClient();
  const form = useForm<Form>({
    defaultValues: {
      name: "",
      identifier: "",
      merchant: false,
      amount: "",
      source: account?.id ?? "",
      destination: "",
      description: "",
    },
  });
  const mutation = useMutation({
    mutationFn: (command: Command) => {
      const input = JSON.stringify(command);
      if (previous.current?.input !== input)
        previous.current = { input, key: crypto.randomUUID() };
      return api(
        command.path,
        "POST",
        command.body,
        session,
        previous.current.key,
      );
    },
    onSuccess: async () => {
      await client.invalidateQueries({
        predicate: (query) => query.queryKey[0] !== "session",
      });
      done(completion[kind]);
    },
  });
  const hasAmount = ["deposit", "transfer", "authorize", "refund"].includes(
    kind,
  );
  const between = kind === "transfer" || kind === "authorize";
  const hasDescription = between || kind === "deposit";
  const stateOnly = ["freeze", "unfreeze", "capture", "cancel"].includes(kind);
  const name = (id: string) =>
    accounts.find((item) => item.id === id)?.name ?? id;

  function prepare(input: Form) {
    setIssue(undefined);
    mutation.reset();
    try {
      const parsed = formSchema.safeParse(input);
      if (!parsed.success)
        throw new Error("Проверьте длину полей и повторите попытку.");
      const values = parsed.data;
      if (kind === "create") {
        if (
          !values.name ||
          !/^[a-z0-9][a-z0-9_-]{1,39}$/.test(values.identifier)
        )
          throw new Error(
            "Укажите название и идентификатор из 2–40 строчных латинских букв, цифр, дефисов или подчёркиваний.",
          );
        setReview({
          path: "/accounts",
          body: {
            name: values.name,
            identifier: values.identifier,
            is_merchant: values.merchant,
          },
          summary: `Создать счёт «${values.name}» (${values.identifier}).`,
        });
      } else if (kind === "deposit") {
        const amount = toCents(values.amount);
        if (!values.source) throw new Error("Выберите счёт.");
        setReview({
          path: "/deposits",
          body: {
            account_id: values.source,
            amount,
            description: values.description,
          },
          summary: `Пополнить счёт «${name(values.source)}» на ${dollars(amount)}.`,
        });
      } else if (between) {
        const amount = toCents(values.amount);
        if (
          !values.source ||
          !values.destination ||
          values.source === values.destination
        )
          throw new Error("Выберите два разных счёта.");
        setReview({
          path: kind === "transfer" ? "/transfers" : "/payments",
          body: {
            source_account_id: values.source,
            destination_account_id: values.destination,
            amount,
            description: values.description,
          },
          summary: `${kind === "transfer" ? "Перевести" : "Зарезервировать"} ${dollars(amount)} со счёта «${name(values.source)}» для счёта «${name(values.destination)}».`,
        });
      } else if (kind === "refund" && payment) {
        const amount = toCents(values.amount);
        if (BigInt(amount) > BigInt(payment.amount) - BigInt(payment.refunded))
          throw new Error("Сумма превышает доступный остаток для возврата.");
        setReview({
          path: `/payments/${payment.id}/refunds`,
          body: { amount },
          summary: `Вернуть плательщику ${dollars(amount)}.`,
        });
      } else if (account) {
        setReview({
          path: `/accounts/${account.id}/${kind}`,
          summary: `${title} «${account.name}».`,
        });
      } else if (payment) {
        setReview({
          path: `/payments/${payment.id}/${kind}`,
          summary:
            kind === "capture"
              ? `Списать из резерва ${dollars(payment.amount)}.`
              : `Освободить резерв ${dollars(payment.amount)} и вернуть средства в доступный остаток плательщика.`,
        });
      }
    } catch (error) {
      setIssue(
        error instanceof Error
          ? error.message
          : "Проверьте данные и повторите попытку.",
      );
    }
  }

  return (
    <Modal
      title={title}
      description={
        review
          ? "Проверьте данные перед подтверждением."
          : "Укажите данные операции."
      }
      onClose={close}
      trigger={trigger}
      pending={mutation.isPending}
    >
      {review ? (
        <div className="review">
          <p>{review.summary}</p>
          {mutation.error && <ErrorMessage error={mutation.error} />}
          <div className="dialog-actions">
            <button
              disabled={mutation.isPending}
              onClick={() => setReview(undefined)}
            >
              Назад
            </button>
            <button
              className="primary"
              disabled={mutation.isPending}
              onClick={() => mutation.mutate(review)}
            >
              {mutation.isPending ? "Отправляем…" : "Подтвердить"}
            </button>
          </div>
        </div>
      ) : (
        <form className="stack" onSubmit={form.handleSubmit(prepare)}>
          {kind === "create" && (
            <>
              <label>
                Название счёта
                <input required maxLength={100} {...form.register("name")} />
              </label>
              <label>
                Идентификатор
                <input
                  required
                  maxLength={40}
                  {...form.register("identifier")}
                />
              </label>
              <label className="checkbox">
                <input type="checkbox" {...form.register("merchant")} /> Счёт
                продавца
              </label>
            </>
          )}
          {(kind === "deposit" || between) && (
            <label>
              {between ? "Счёт отправителя" : "Счёт"}
              <select required {...form.register("source")}>
                <option value="">Выберите счёт</option>
                {accounts
                  .filter((item) => item.status === "active")
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} · {item.identifier}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {between && (
            <label>
              Счёт получателя
              <select required {...form.register("destination")}>
                <option value="">Выберите счёт</option>
                {accounts
                  .filter((item) => item.status === "active")
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} · {item.identifier}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {hasAmount && (
            <label>
              Сумма (USD)
              <input
                required
                inputMode="decimal"
                placeholder="0,00"
                {...form.register("amount")}
              />
            </label>
          )}
          {hasDescription && (
            <label>
              Description <span className="muted">(необязательно)</span>
              <input maxLength={240} {...form.register("description")} />
            </label>
          )}
          {stateOnly && <p className="muted">{account?.name ?? payment?.id}</p>}
          {issue && <ErrorMessage error={new Error(issue)} />}
          <div className="dialog-actions">
            <button type="button" onClick={close}>
              Закрыть
            </button>
            <button className="primary">Проверить</button>
          </div>
        </form>
      )}
    </Modal>
  );
}
