import { useMutation, useQuery } from "@tanstack/react-query";
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  ArrowRightLeft,
  BookOpen,
  ChevronRight,
  CircleCheck,
  CreditCard,
  Ellipsis,
  LockKeyhole,
  Plus,
  ScanLine,
  Wallet,
} from "lucide-react";
import { useState, type MouseEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  api,
  type Account,
  type Entry,
  type Page,
  type Payment,
  type PaymentDetails,
  type Report,
  type Session,
  type Transaction,
} from "./api";
import { ErrorMessage, Loading, Pager, ShortId, Status } from "./components";
import { dollars } from "./money";
import {
  balanceLabels,
  issueLabels,
  operationLabels,
  statusLabels,
} from "./labels";
import type { Operation } from "./operation";

const limit = 12;
const kinds = [
  "deposit",
  "transfer",
  "authorize",
  "capture",
  "cancel",
  "refund",
];
const title = (action: string) => operationLabels[action] ?? action;
const time = (value: string) =>
  new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
type PageProps = {
  session: Session;
  open: (operation: Operation) => void;
  accounts: Account[];
};

function action(
  event: MouseEvent<HTMLButtonElement>,
  open: PageProps["open"],
  kind: Operation["kind"],
  account?: Account,
  payment?: Payment,
) {
  const trigger = event.currentTarget;
  trigger.closest("details")?.removeAttribute("open");
  open({
    kind,
    account,
    payment,
    trigger: trigger.closest("details")?.querySelector("summary") ?? trigger,
  });
}

function Intro({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="intro">
      <div>
        <h1>{title}</h1>
        <p>{subtitle}</p>
      </div>
      {children}
    </div>
  );
}

export function Accounts({ session, open }: PageProps) {
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState("");
  const query = useQuery({
    queryKey: ["accounts", offset, status],
    queryFn: () =>
      api<Page<Account>>(
        `/accounts?limit=${limit}&offset=${offset}${status ? "&status=" + status : ""}`,
      ),
  });
  return (
    <>
      <Intro
        title="Счета"
        subtitle="Управляйте счетами и резервами в виртуальных долларах США."
      >
        <button
          className="primary"
          onClick={(event) => action(event, open, "create")}
        >
          <Plus size={17} />
          Создать счёт
        </button>
      </Intro>
      <section className="panel">
        <div className="panel-top">
          <h2>
            <Wallet size={17} /> Список счетов
          </h2>
          <div className="filters">
            <label className="sr-only" htmlFor="account-status">
              Статус счёта
            </label>
            <select
              id="account-status"
              value={status}
              onChange={(event) => {
                setStatus(event.target.value);
                setOffset(0);
              }}
            >
              <option value="">Все статусы</option>
              <option value="active">Активен</option>
              <option value="frozen">Заморожен</option>
              <option value="closed">Закрыт</option>
            </select>
          </div>
        </div>
        {query.isPending ? (
          <Loading />
        ) : query.error ? (
          <ErrorMessage error={query.error} />
        ) : (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Счёт</th>
                    <th>Статус</th>
                    <th className="amount">Доступно</th>
                    <th className="amount">В резерве</th>
                    <th className="amount">Общий остаток</th>
                    <th>
                      <span className="sr-only">Действия</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((account) => (
                    <tr key={account.id}>
                      <td>
                        <div className="account-cell">
                          <span className="row-icon">
                            <Wallet size={17} />
                          </span>
                          <div>
                            <strong>{account.name}</strong>
                            <code>{account.identifier}</code>
                          </div>
                        </div>
                      </td>
                      <td>
                        <Status>{account.status}</Status>
                      </td>
                      <td className="amount">{dollars(account.available)}</td>
                      <td className="amount muted">
                        {dollars(account.reserved)}
                      </td>
                      <td className="amount">
                        <strong>{dollars(account.total)}</strong>
                      </td>
                      <td>
                        <details className="row-menu">
                          <summary
                            aria-label={`Действия со счётом ${account.name}`}
                          >
                            <Ellipsis size={19} />
                          </summary>
                          <div className="menu">
                            <Link to={`/transactions?account=${account.id}`}>
                              Посмотреть операции <ArrowRight size={14} />
                            </Link>
                            {account.status === "active" && (
                              <>
                                {session.role === "admin" && (
                                  <button
                                    onClick={(event) =>
                                      action(event, open, "deposit", account)
                                    }
                                  >
                                    <ArrowDownToLine size={15} />
                                    Пополнить
                                  </button>
                                )}
                                <button
                                  onClick={(event) =>
                                    action(event, open, "transfer", account)
                                  }
                                >
                                  <ArrowRightLeft size={15} />
                                  Перевести
                                </button>
                                <button
                                  onClick={(event) =>
                                    action(event, open, "authorize", account)
                                  }
                                >
                                  <CreditCard size={15} />
                                  Создать платёж
                                </button>
                              </>
                            )}
                            {session.role === "admin" &&
                              account.status !== "closed" && (
                                <button
                                  onClick={(event) =>
                                    action(
                                      event,
                                      open,
                                      account.status === "active"
                                        ? "freeze"
                                        : "unfreeze",
                                      account,
                                    )
                                  }
                                >
                                  <LockKeyhole size={15} />
                                  {account.status === "active"
                                    ? "Заморозить счёт"
                                    : "Разморозить счёт"}
                                </button>
                              )}
                          </div>
                        </details>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!query.data.items.length && (
              <div className="empty">
                <Wallet size={22} />
                <strong>Счета не найдены</strong>
                <span>Создайте счёт или измените фильтр по статусу.</span>
              </div>
            )}
            <Pager
              offset={offset}
              limit={limit}
              more={query.data.has_more}
              change={setOffset}
            />
          </>
        )}
      </section>
    </>
  );
}

function ReconciliationPanel({ session }: { session: Session }) {
  const mutation = useMutation({
    mutationFn: () =>
      api<Report>("/reconciliation/run", "POST", undefined, session),
  });
  return (
    <section className="panel reconciliation">
      <div className="panel-top">
        <div className="panel-label">
          <ScanLine size={18} />
          <div>
            <h2>Сверка</h2>
            <p>Сопоставьте проводки, остатки и данные платежей.</p>
          </div>
        </div>
        <button disabled={mutation.isPending} onClick={() => mutation.mutate()}>
          {mutation.isPending ? "Выполняется сверка…" : "Запустить сверку"}
        </button>
      </div>
      {mutation.error && <ErrorMessage error={mutation.error} />}
      {mutation.data && (
        <div className="report" role="status">
          <Status>{mutation.data.status}</Status>
          <span>Счетов: {mutation.data.checked_accounts}</span>
          <span>Операций: {mutation.data.checked_transactions}</span>
          <span>Расхождений: {mutation.data.detected_issues.length}</span>
          <span>{mutation.data.duration_ms.toLocaleString("ru-RU")} мс</span>
          <span>{time(mutation.data.checked_at)}</span>
          {mutation.data.detected_issues.length > 0 && (
            <ul>
              {mutation.data.detected_issues.map((issue) => (
                <li key={issue.code + issue.id}>
                  {issueLabels[issue.code] ?? issue.code}{" "}
                  <code>{issue.id}</code>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

export function Transactions({ session, accounts }: PageProps) {
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useSearchParams();
  const [kind, setKind] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const account = search.get("account") ?? "";
  const name = (id: string | null) =>
    accounts.find((item) => item.id === id)?.name;
  const filters = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (kind) filters.set("kind", kind);
  if (account) filters.set("account_id", account);
  if (start) filters.set("start", new Date(start + "T00:00:00").toISOString());
  if (end) {
    const next = new Date(end + "T00:00:00");
    next.setDate(next.getDate() + 1);
    filters.set("end", next.toISOString());
  }
  const query = useQuery({
    queryKey: ["transactions", filters.toString()],
    queryFn: () => api<Page<Transaction>>("/transactions?" + filters),
  });
  return (
    <>
      <Intro
        title="Операции"
        subtitle="Просматривайте проведённые операции и бухгалтерские проводки."
      />
      <section className="panel">
        <div className="panel-top listing">
          <h2>
            <ArrowRightLeft size={17} /> История операций
          </h2>
          <div className="filters">
            <select
              aria-label="Вид операции"
              value={kind}
              onChange={(event) => {
                setKind(event.target.value);
                setOffset(0);
              }}
            >
              <option value="">Все виды</option>
              {kinds.map((item) => (
                <option key={item} value={item}>
                  {title(item)}
                </option>
              ))}
            </select>
            <select
              aria-label="Фильтр по счёту"
              value={account}
              onChange={(event) => {
                setSearch(
                  event.target.value ? { account: event.target.value } : {},
                );
                setOffset(0);
              }}
            >
              <option value="">Все счета</option>
              {account && !accounts.some((item) => item.id === account) && (
                <option value={account}>{account.slice(0, 8)}</option>
              )}
              {accounts.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
            <label className="date-filter">
              От
              <input
                type="date"
                value={start}
                onChange={(event) => {
                  setStart(event.target.value);
                  setOffset(0);
                }}
              />
            </label>
            <label className="date-filter">
              До
              <input
                type="date"
                value={end}
                onChange={(event) => {
                  setEnd(event.target.value);
                  setOffset(0);
                }}
              />
            </label>
          </div>
        </div>
        {query.isPending ? (
          <Loading />
        ) : query.error ? (
          <ErrorMessage error={query.error} />
        ) : (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Операция</th>
                    <th>Вид</th>
                    <th>Отправитель</th>
                    <th>Получатель</th>
                    <th className="amount">Сумма</th>
                    <th>Статус</th>
                    <th>Дата создания</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {query.data.items.map((tx) => (
                    <tr key={tx.id}>
                      <td>
                        <Link
                          className="data-link"
                          to={`/transactions/${tx.id}`}
                        >
                          <ShortId id={tx.id} />
                        </Link>
                      </td>
                      <td>
                        <strong>{title(tx.kind)}</strong>
                      </td>
                      <td>
                        {tx.source_id
                          ? (name(tx.source_id) ?? (
                              <ShortId id={tx.source_id} />
                            ))
                          : "Казначейство"}
                      </td>
                      <td>
                        {name(tx.destination_id) ?? (
                          <ShortId id={tx.destination_id} />
                        )}
                      </td>
                      <td className="amount">{dollars(tx.amount)}</td>
                      <td>
                        <Status>{tx.status}</Status>
                      </td>
                      <td className="muted">{time(tx.created_at)}</td>
                      <td>
                        <Link
                          className="icon-button"
                          aria-label={`Открыть операцию ${tx.id}`}
                          to={`/transactions/${tx.id}`}
                        >
                          <ChevronRight size={17} />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!query.data.items.length && (
              <div className="empty">
                <ArrowRightLeft size={22} />
                <strong>Операции не найдены</strong>
                <span>Измените фильтры или проведите операцию.</span>
              </div>
            )}
            <Pager
              offset={offset}
              limit={limit}
              more={query.data.has_more}
              change={setOffset}
            />
          </>
        )}
      </section>
      {session.role === "admin" && <ReconciliationPanel session={session} />}
    </>
  );
}

function Ledger({ entries }: { entries: Entry[] }) {
  const total = (side: Entry["side"]) =>
    entries.reduce(
      (sum, entry) => sum + (entry.side === side ? BigInt(entry.amount) : 0n),
      0n,
    );
  const debit = total("debit"),
    credit = total("credit");
  return (
    <section className="panel">
      <div className="panel-top">
        <h2>
          <BookOpen size={17} /> Двойная бухгалтерская запись
        </h2>
        <Status>
          {entries.length > 0 && debit === credit ? "balanced" : "imbalance"}
        </Status>
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Бухгалтерский счёт</th>
              <th>Тип остатка</th>
              <th className="amount">Дебет</th>
              <th className="amount">Кредит</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry) => (
              <tr key={entry.id}>
                <td>
                  {entry.bucket === "treasury"
                    ? "Казначейство"
                    : entry.account_name}
                </td>
                <td>{balanceLabels[entry.bucket] ?? entry.bucket}</td>
                <td className="amount">
                  {dollars(entry.side === "debit" ? entry.amount : "0")}
                </td>
                <td className="amount">
                  {dollars(entry.side === "credit" ? entry.amount : "0")}
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={2}>Итого</td>
              <td className="amount">{dollars(debit)}</td>
              <td className="amount">{dollars(credit)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  );
}

function PaymentPanel({
  paymentId,
  open,
}: {
  paymentId: string;
  open: PageProps["open"];
}) {
  const query = useQuery({
    queryKey: ["payments", paymentId],
    queryFn: () => api<PaymentDetails>("/payments/" + paymentId),
  });
  if (query.isPending) return <Loading />;
  if (query.error) return <ErrorMessage error={query.error} />;
  const payment = query.data;
  return (
    <section className="panel">
      <div className="panel-top">
        <h2>
          <CreditCard size={17} /> Данные платежа
        </h2>
        <Status>{payment.status}</Status>
      </div>
      <dl className="metadata">
        <div>
          <dt>Идентификатор платежа</dt>
          <dd>
            <code>{payment.id}</code>
          </dd>
        </div>
        <div>
          <dt>Авторизовано</dt>
          <dd>{dollars(payment.amount)}</dd>
        </div>
        <div>
          <dt>Возвращено</dt>
          <dd>{dollars(payment.refunded)}</dd>
        </div>
      </dl>
      {payment.history.length > 0 && (
        <ol className="history">
          {payment.history.map((event, index) => (
            <li key={event.operation + index}>
              <CircleCheck size={16} />
              <strong>{title(event.operation)}</strong>
              <span>
                {event.details.from
                  ? (statusLabels[event.details.from] ?? event.details.from) +
                    " → "
                  : ""}
                {event.details.to &&
                  (statusLabels[event.details.to] ?? event.details.to)}
              </span>
              <time>{time(event.created_at)}</time>
            </li>
          ))}
        </ol>
      )}
      <div className="panel-actions">
        {payment.status === "authorized" && (
          <>
            <button
              onClick={(event) =>
                action(event, open, "cancel", undefined, payment)
              }
            >
              Отменить платёж
            </button>
            <button
              className="primary"
              onClick={(event) =>
                action(event, open, "capture", undefined, payment)
              }
            >
              Подтвердить списание
            </button>
          </>
        )}
        {["captured", "partially_refunded"].includes(payment.status) && (
          <button
            className="primary"
            onClick={(event) =>
              action(event, open, "refund", undefined, payment)
            }
          >
            Оформить возврат
          </button>
        )}
      </div>
    </section>
  );
}

export function TransactionDetails({ open, accounts }: PageProps) {
  const { id } = useParams<{ id: string }>();
  const path = "/transactions/" + id;
  const tx = useQuery({
    queryKey: ["transaction", id],
    queryFn: () => api<Transaction>(path),
  });
  const entries = useQuery({
    queryKey: ["entries", id],
    queryFn: () => api<Entry[]>(path + "/entries"),
    enabled: !!tx.data,
  });
  const accountName = (item: string | null) =>
    accounts.find((account) => account.id === item)?.name ??
    item ??
    "Казначейство";
  return (
    <>
      <Link className="back" to="/transactions">
        <ArrowLeft size={15} /> История операций
      </Link>
      <Intro
        title={tx.data ? title(tx.data.kind) : "Данные операции"}
        subtitle={tx.data?.id ?? "Бухгалтерская запись"}
      />
      {tx.isPending ? (
        <Loading />
      ) : tx.error ? (
        <ErrorMessage error={tx.error} />
      ) : (
        <>
          <section className="panel">
            <div className="panel-top">
              <h2>Сводка по операции</h2>
              <Status>{tx.data.status}</Status>
            </div>
            <dl className="metadata">
              <div>
                <dt>Сумма</dt>
                <dd className="headline-amount">{dollars(tx.data.amount)}</dd>
              </div>
              <div>
                <dt>Источник</dt>
                <dd>{accountName(tx.data.source_id)}</dd>
              </div>
              <div>
                <dt>Получатель</dt>
                <dd>{accountName(tx.data.destination_id)}</dd>
              </div>
              <div>
                <dt>Дата создания</dt>
                <dd>{time(tx.data.created_at)}</dd>
              </div>
              {tx.data.description && (
                <div>
                  <dt>Описание</dt>
                  <dd>{tx.data.description}</dd>
                </div>
              )}
            </dl>
          </section>
          {tx.data.payment_id && (
            <PaymentPanel paymentId={tx.data.payment_id} open={open} />
          )}
          {entries.isPending ? (
            <Loading />
          ) : entries.error ? (
            <ErrorMessage error={entries.error} />
          ) : (
            <Ledger entries={entries.data} />
          )}
        </>
      )}
    </>
  );
}
