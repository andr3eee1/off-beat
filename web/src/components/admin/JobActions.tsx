"use client";

import { useState } from "react";
import { adminFetch, errorText, jobName, FINAL, type AdminJob } from "@/lib/admin";
import { Confirm } from "./ui";

type Action = "cancel" | "retry" | "delete";

const COPY: Record<Action, { title: string; button: string; body: (name: string) => string; danger: boolean }> = {
  cancel: {
    title: "Cancel this job?",
    button: "Cancel job",
    body: (n) => `${n} stops. A queued job stops now, a running one when its current stage ends. You can retry it later.`,
    danger: true,
  },
  retry: {
    title: "Retry this job?",
    button: "Retry job",
    body: (n) => `${n} goes back in the queue and starts over from the beginning.`,
    danger: false,
  },
  delete: {
    title: "Delete this job?",
    button: "Delete job",
    body: (n) => `${n} and all its files, clips included, are deleted for good. This can't be undone.`,
    danger: true,
  },
};

interface Props {
  job: AdminJob;
  // Called with the new job, or null when it was deleted.
  onChange: (job: AdminJob | null) => void;
  compact?: boolean;
}

// Cancel / Retry / Delete for one job, each behind a confirm dialog. Only the
// actions the job's state allows are shown (contracts: 409 wrong_state).
export default function JobActions({ job, onChange, compact }: Props) {
  const [action, setAction] = useState<Action | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ended = FINAL.includes(job.status);
  const can: Action[] = [];
  if (!ended) can.push("cancel");
  if (job.status === "failed") can.push("retry");
  if (ended) can.push("delete");

  async function run() {
    if (!action) return;
    setBusy(true);
    setError(null);
    try {
      const path = `/admin/jobs/${encodeURIComponent(job.id)}`;
      if (action === "delete") {
        await adminFetch(path, { method: "DELETE" });
        onChange(null);
      } else {
        onChange(await adminFetch<AdminJob>(`${path}/${action}`, { method: "POST" }));
      }
      setAction(null);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  if (can.length === 0) return null;
  const copy = action ? COPY[action] : null;
  return (
    <div className={`job-actions${compact ? " job-actions-compact" : ""}`}>
      {can.map((a) => (
        <button
          key={a}
          type="button"
          className={`btn btn-small${a === "retry" ? "" : " btn-quiet"}`}
          onClick={() => {
            setError(null);
            setAction(a);
          }}
          aria-label={`${COPY[a].button}: ${jobName(job)}`}
        >
          {a === "cancel" ? "Cancel" : a === "retry" ? "Retry" : "Delete"}
        </button>
      ))}
      <Confirm
        open={action !== null}
        title={copy?.title ?? ""}
        body={copy?.body(jobName(job)) ?? ""}
        action={copy?.button ?? ""}
        danger={copy?.danger}
        busy={busy}
        error={error}
        onConfirm={run}
        onClose={() => !busy && setAction(null)}
      />
    </div>
  );
}
