import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  X,
} from "lucide-react";
import type { ReactNode } from "react";
import { ApiError } from "./api";
import { statusLabels } from "./labels";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "./ui/dialog";

export function ErrorMessage({ error }: { error: unknown }) {
  const message =
    error instanceof Error ? error.message : "Запрос не выполнен.";
  return (
    <div className="feedback error" role="alert">
      <AlertCircle size={16} />
      <span>
        {message}
        {error instanceof ApiError && error.requestId && (
          <small>Запрос {error.requestId}</small>
        )}
      </span>
    </div>
  );
}

export function Notice({
  children,
  dismiss,
}: {
  children: ReactNode;
  dismiss: () => void;
}) {
  return (
    <div className="toast" role="status">
      <CircleCheck size={18} />
      {children}
      <button
        className="icon-button"
        aria-label="Закрыть уведомление"
        onClick={dismiss}
      >
        <X size={16} />
      </button>
    </div>
  );
}

export function Status({ children }: { children: string }) {
  return (
    <span className={`status status-${children}`}>
      <i />
      {statusLabels[children] ?? children}
    </span>
  );
}

export function Loading() {
  return (
    <div className="skeletons" role="status" aria-label="Загрузка">
      <div />
      <div />
      <div />
    </div>
  );
}

export function Pager({
  offset,
  limit,
  more,
  change,
}: {
  offset: number;
  limit: number;
  more: boolean;
  change: (offset: number) => void;
}) {
  return (
    <div className="pagination">
      <span>Страница {Math.floor(offset / limit) + 1}</span>
      <button
        aria-label="Предыдущая страница"
        disabled={offset === 0}
        onClick={() => change(offset - limit)}
      >
        <ChevronLeft size={17} />
      </button>
      <button
        aria-label="Следующая страница"
        disabled={!more}
        onClick={() => change(offset + limit)}
      >
        <ChevronRight size={17} />
      </button>
    </div>
  );
}

export function ShortId({ id }: { id: string | null }) {
  return id ? (
    <code title={id}>{id.slice(0, 8)}</code>
  ) : (
    <span className="muted">—</span>
  );
}

export function Modal({
  title,
  description,
  onClose,
  trigger,
  pending,
  children,
}: {
  title: string;
  description: string;
  onClose: () => void;
  trigger: HTMLElement | null;
  pending: boolean;
  children: ReactNode;
}) {
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !pending) onClose();
      }}
    >
      <DialogContent
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          trigger?.focus();
        }}
      >
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>{description}</DialogDescription>
        <DialogClose asChild>
          <button
            aria-label="Закрыть диалог"
            disabled={pending}
            className="icon-button close"
          >
            <X size={19} />
          </button>
        </DialogClose>
        {children}
      </DialogContent>
    </Dialog>
  );
}
