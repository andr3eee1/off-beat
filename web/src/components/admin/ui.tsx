"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { STATUS_LABEL, type AdminJob, type AdminJobStatus } from "@/lib/admin";

export function StatusPill({ status }: { status: AdminJobStatus }) {
  const tone = status === "done" ? "ok" : status === "failed" ? "bad" : status === "queued" ? "idle" : "run";
  return <span className={`pill pill-${tone}`}>{STATUS_LABEL[status]}</span>;
}

export function Bar({ job }: { job: Pick<AdminJob, "progress" | "status"> }) {
  const pct = Math.max(0, Math.min(100, job.progress));
  return (
    <div
      className={`bar${job.status === "failed" ? " bar-bad" : ""}`}
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      aria-label={`${STATUS_LABEL[job.status]}, ${pct}%`}
    >
      <i style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Loading({ what }: { what: string }) {
  return (
    <p className="admin-state" role="status">
      <span className="admin-spinner" aria-hidden="true" />
      Loading {what}…
    </p>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="admin-state admin-empty">{children}</p>;
}

export function Failed({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="admin-state admin-failed" role="alert">
      <p>{message}</p>
      {onRetry && (
        <button type="button" className="btn" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

interface ConfirmProps {
  open: boolean;
  title: string;
  body: ReactNode;
  action: string;
  danger?: boolean;
  busy?: boolean;
  error?: string | null;
  onConfirm: () => void;
  onClose: () => void;
}

// A real <dialog>: focus moves in, Escape closes, the page behind is inert.
export function Confirm({ open, title, body, action, danger, busy, error, onConfirm, onClose }: ConfirmProps) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} className="confirm" onClose={onClose} aria-labelledby="confirm-title">
      <h2 id="confirm-title">{title}</h2>
      <div className="confirm-body">{body}</div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="confirm-actions">
        <button type="button" className="btn" onClick={onClose} autoFocus>
          Keep it
        </button>
        <button
          type="button"
          className={`btn ${danger ? "btn-danger" : "btn-primary"}`}
          disabled={busy}
          onClick={onConfirm}
        >
          {busy ? "Working…" : action}
        </button>
      </div>
    </dialog>
  );
}
