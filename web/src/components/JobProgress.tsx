"use client";

import { useEffect, useState } from "react";
import { getJob } from "@/lib/api";
import type { JobStage, JobStatus } from "@/lib/types";

const POLL_MS = 1000;
const MAX_POLL_ERRORS = 5;

const STEPS: { stage: JobStage; label: string; detail: string }[] = [
  { stage: "queued", label: "Queued", detail: "Upload received" },
  { stage: "analyzing", label: "Listening", detail: "Beats, downbeats, hook, drop and lyrics" },
  { stage: "rendering", label: "Cutting clips", detail: "Ten 9:16 clips, each cut on a downbeat" },
  { stage: "generating_copy", label: "Writing captions", detail: "Captions, hashtags and a posting plan" },
  { stage: "done", label: "Ready", detail: "Play them below" },
];

const FINAL: JobStage[] = ["done", "failed"];

interface Props {
  initial: JobStatus;
  onUpdate?: (job: JobStatus) => void;
}

// Polls GET /jobs/{id} and shows where the pipeline is. The overall percentage
// is drawn by the beat ruler at the top of the page.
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
  const currentIndex = STEPS.findIndex((s) => s.stage === job.status);
  const progress = Math.min(100, Math.max(0, job.progress));

  return (
    <section className="progress" aria-live="polite">
      <div className="progress-num">
        <span className="progress-pct">{failed ? "Stopped" : `${progress}%`}</span>
        <span className="progress-label">
          {failed ? "Making clips failed" : (STEPS[currentIndex]?.label ?? job.status)}
        </span>
      </div>
      <ol className="steps">
        {STEPS.map((step, i) => {
          let state = "todo";
          if (job.status === "done" || i < currentIndex) state = "done";
          else if (i === currentIndex) state = "active";
          return (
            <li key={step.stage} className={`step step-${state}`}>
              <span className="step-label">{step.label}</span>
              <span className="step-detail">{step.detail}</span>
            </li>
          );
        })}
      </ol>
      {failed && (
        <p className="error" role="alert">
          {job.error || "The pipeline stopped before the clips were finished. Try the upload again."}
        </p>
      )}
      {pollError && <p className="error">{pollError}</p>}
    </section>
  );
}
