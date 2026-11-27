export type Session = { username: string; role: string; csrf: string };
export type Account = {
  id: string;
  name: string;
  identifier: string;
  currency: "USD";
  available: string;
  reserved: string;
  total: string;
  status: string;
};
export type Transaction = {
  id: string;
  kind: string;
  amount: string;
  source_id: string | null;
  destination_id: string;
  payment_id: string | null;
  description: string;
  created_at: string;
  status: string;
};
export type Payment = {
  id: string;
  source_id: string;
  destination_id: string;
  amount: string;
  refunded: string;
  status: string;
  description: string;
  created_at: string;
};
export type PaymentDetails = Payment & {
  history: {
    operation: string;
    created_at: string;
    details: { from?: string; to?: string };
  }[];
};
export type Entry = {
  id: string;
  account_name: string;
  bucket: string;
  side: "debit" | "credit";
  amount: string;
};
export type Page<T> = { items: T[]; has_more: boolean };
export type Report = {
  status: string;
  checked_accounts: number;
  checked_transactions: number;
  detected_issues: { code: string; id: string }[];
  duration_ms: number;
  checked_at: string;
};
export type Mutation = {
  transaction_id: string;
  payment_id?: string;
  status?: string;
};

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public requestId?: string,
  ) {
    super(message);
  }
}

export async function api<T>(
  path: string,
  method = "GET",
  body?: object,
  session?: Session,
  key?: string,
): Promise<T> {
  const headers = new Headers();
  if (body) headers.set("Content-Type", "application/json");
  if (session) headers.set("X-CSRF-Token", session.csrf);
  if (key) headers.set("Idempotency-Key", key);
  const response = await fetch("/api/v1" + path, {
    method,
    headers,
    credentials: "same-origin",
    body: body ? JSON.stringify(body) : undefined,
  }).catch(() => {
    throw new ApiError("Не удалось связаться с сервером.", 503);
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new ApiError(
      data.error?.message ?? "Сервер не смог выполнить запрос.",
      response.status,
      data.error?.request_id,
    );
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}
