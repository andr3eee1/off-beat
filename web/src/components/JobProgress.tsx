"use client";

import { useEffect, useState } from "react";
import { ApiError, getJob } from "@/lib/api";
import type { JobStage, JobStatus } from "@/lib/types";

const POLL_MS = 1000;
const MAX_POLL_ERRORS = 5;

const STEPS: { stage: JobStage; label: string }[] = [
  { stage: "analyzing", label: "Listening" },
  { stage: "rendering", label: "Cutting clips" },
  { stage: "generating_copy", label: "Writing captions" },
];

const FINAL: JobStage[] = ["done", "failed"];

interface Props {
  initial: JobStatus;
  onUpdate?: (job: JobStatus) => void;
}

// Polls GET /jobs/{id} and shows the current step in one line. The overall
// percentage is also drawn by the beat ruler at the top of the page.
export default function JobProgress({ initial, onUpdate }: Props) {
  const [job, setJob] = useState<JobStatus>(initial);
  const [pollError, setPollError] = useState<string | null>(null);

  useEffect(() => {
    if (FINAL.includes(initial.status)) return;

    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;

    async function poll() {
      try {
        const next = await getJob(initial.id, controller.signal);
        failures = 0;
        setPollError(null);
        setJob(next);
        onUpdate?.(next);
        if (FINAL.includes(next.status)) return;
      } catch (err) {
        if (controller.signal.aborted) return;
        // Not this account's (404) or logged out (401): asking again won't help.
        if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
          setPollError(err.message);
          return;
        }
        failures += 1;
        const message = err instanceof Error ? err.message : "Lost connection";
        if (failures >= MAX_POLL_ERRORS) {
          setPollError(`${message}. Stopped checking.`);
          return;
        }
        setPollError(`${message}. Retrying.`);
      }
      timer = setTimeout(poll, POLL_MS);
    }

    timer = setTimeout(poll, POLL_MS);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
    // Poll once per job id; onUpdate identity changes must not restart polling.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial.id, initial.status]);

  const failed = job.status === "failed";
  const done = job.status === "done";
  const current = STEPS.findIndex((s) => s.stage === job.status);
  const progress = Math.min(100, Math.max(0, job.progress));

  // While a step runs, the highlighted step names it; otherwise say the state.
  let label: string | null = null;
  if (failed) label = "Making clips failed";
  else if (done) label = `${job.clips.length} clips ready`;
  else if (current < 0) label = "Queued";

  return (
    <div className="progress" aria-live="polite">
      <span className="progress-pct">{failed ? "Stopped" : `${progress}%`}</span>
      {label && <span className="progress-label">{label}</span>}
      {!done && !failed && (
        <ol className="steps" aria-label="Steps">
          {STEPS.map((step, i) => (
            <li
              key={step.stage}
              className={i < current ? "step-done" : i === current ? "step-active" : undefined}
              aria-current={i === current ? "step" : undefined}
            >
              {step.label}
            </li>
          ))}
        </ol>
      )}
      {failed && (
        <p className="error" role="alert">
          {job.error || "The pipeline stopped before the clips were finished. Try again."}
        </p>
      )}
      {pollError && <p className="error">{pollError}</p>}
    </div>
  );
}
