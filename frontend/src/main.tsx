import {
  QueryClient,
  QueryClientProvider,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { ArrowRightLeft, Layers3, LogOut, Plus, Wallet } from "lucide-react";
import { useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Navigate,
  NavLink,
  Route,
  Routes,
} from "react-router-dom";
import { api, ApiError, type Account, type Page, type Session } from "./api";
import { ErrorMessage, Loading, Notice } from "./components";
import { OperationDialog, type Operation } from "./operation";
import { Accounts, TransactionDetails, Transactions } from "./pages";
import "./styles.css";

const client = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (attempt, error) =>
        !(error instanceof ApiError && error.status < 500) && attempt < 1,
    },
  },
});

function Brand() {
  return (
    <div className="brand">
      <span className="brand-icon">
        <Layers3 size={21} />
      </span>
      <div>
        <strong>Платёжная система</strong>
        <small>Консоль процессинга</small>
      </div>
    </div>
  );
}

function Login() {
  const cache = useQueryClient();
  const login = useMutation({
    mutationFn: (data: { username: string; password: string }) =>
      api<Session>("/auth/login", "POST", data),
    onSuccess: (session) => cache.setQueryData(["session"], session),
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    login.mutate({
      username: String(data.get("username")),
      password: String(data.get("password")),
    });
  }
  return (
    <div className="login">
      <section className="login-card">
        <Brand />
        <h1>Войти</h1>
        <p>Войдите, чтобы управлять виртуальными платежами.</p>
        <form onSubmit={submit} className="stack">
          <label>
            Имя пользователя
            <input
              name="username"
              autoComplete="username"
              maxLength={80}
              required
            />
          </label>
          <label>
            Пароль
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              maxLength={256}
              required
            />
          </label>
          {login.error && <ErrorMessage error={login.error} />}
          <button className="primary" disabled={login.isPending}>
            {login.isPending ? "Входим…" : "Войти"}
          </button>
        </form>
      </section>
    </div>
  );
}

async function accountDirectory(): Promise<Account[]> {
  const items: Account[] = [];
  let offset = 0;
  while (true) {
    const page = await api<Page<Account>>(
      `/accounts?limit=100&offset=${offset}`,
    );
    items.push(...page.items);
    if (!page.has_more) return items;
    offset += 100;
  }
}

function Console({ session }: { session: Session }) {
  const cache = useQueryClient();
  const [operation, setOperation] = useState<Operation>();
  const [notice, setNotice] = useState<string>();
  const accounts = useQuery({
    queryKey: ["account-directory"],
    queryFn: accountDirectory,
  });
  const logout = useMutation({
    mutationFn: () => api("/auth/logout", "POST", undefined, session),
    onSuccess: () => {
      cache.removeQueries({
        predicate: (query) => query.queryKey[0] !== "session",
      });
      cache.setQueryData(["session"], null);
    },
  });
  const props = { session, open: setOperation, accounts: accounts.data ?? [] };
  return (
    <div className="shell">
      <aside>
        <Brand />
        <nav aria-label="Основная навигация">
          <NavLink to="/accounts">
            <Wallet size={17} />
            Счета
          </NavLink>
          <NavLink to="/transactions">
            <ArrowRightLeft size={17} />
            Операции
          </NavLink>
        </nav>
        <div className="signed-in">
          <span className="avatar">
            {session.username.slice(0, 2).toUpperCase()}
          </span>
          <span>
            <strong>{session.username}</strong>
            <small>
              {session.role === "admin" ? "Администратор" : "Оператор"}
            </small>
          </span>
          <button
            className="icon-button"
            title="Выйти"
            aria-label="Выйти"
            onClick={() => logout.mutate()}
            disabled={logout.isPending}
          >
            <LogOut size={17} />
          </button>
        </div>
      </aside>
      <div className="workspace">
        <header>
          <span className="environment">
            <i /> Виртуальные USD
          </span>
          <button
            onClick={(event) =>
              setOperation({ kind: "authorize", trigger: event.currentTarget })
            }
          >
            <Plus size={16} />
            Создать платёж
          </button>
        </header>
        <main>
          {logout.error && <ErrorMessage error={logout.error} />}
          {accounts.error && <ErrorMessage error={accounts.error} />}
          <Routes>
            <Route path="/accounts" element={<Accounts {...props} />} />
            <Route path="/transactions" element={<Transactions {...props} />} />
            <Route
              path="/transactions/:id"
              element={<TransactionDetails {...props} />}
            />
            <Route path="*" element={<Navigate to="/accounts" replace />} />
          </Routes>
        </main>
      </div>
      {operation && (
        <OperationDialog
          operation={operation}
          accounts={props.accounts}
          session={session}
          close={() => setOperation(undefined)}
          done={(message) => {
            setOperation(undefined);
            setNotice(message);
          }}
        />
      )}
      {notice && <Notice dismiss={() => setNotice(undefined)}>{notice}</Notice>}
    </div>
  );
}

function App() {
  const session = useQuery({
    queryKey: ["session"],
    queryFn: async () => {
      try {
        return await api<Session>("/auth/me");
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }
    },
    staleTime: 60_000,
  });
  if (session.isPending) return <Loading />;
  if (session.error)
    return (
      <div className="login">
        <ErrorMessage error={session.error} />
      </div>
    );
  return session.data ? <Console session={session.data} /> : <Login />;
}

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </QueryClientProvider>,
);
