"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { ADMIN_API, adminFetch, errorText, FINAL, jobName, seconds, when, type AdminJob, type Queue } from "@/lib/admin";
import JobActions from "./JobActions";
import { Bar, Empty, Failed, Loading, StatusPill } from "./ui";

type Link_ = "connecting" | "live" | "reconnecting";

// The queue as it moves: one GET for the start, then Server-Sent Events. When
// the stream drops, the queue is read every 3 s until it is back, and read
// once more on reconnect so nothing is missed.
export default function LiveQueue() {
  const [queue, setQueue] = useState<Queue | null>(null);
  const [finished, setFinished] = useState<AdminJob[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [link, setLink] = useState<Link_>("connecting");
  const [, tick] = useState(0);
  const removed = useRef(new Set<string>());

  const load = useCallback(async () => {
    try {
      setQueue(await adminFetch<Queue>("/admin/queue"));
      setError(null);
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  const apply = useCallback((job: AdminJob) => {
    if (removed.current.has(job.id)) return;
    setQueue((q) => {
      if (!q) return q;
      const running = q.running.filter((j) => j.id !== job.id);
      const queued = q.queued.filter((j) => j.id !== job.id);
      if (job.status === "queued") queued.push(job);
      else if (!FINAL.includes(job.status)) running.push(job);
      queued.sort((a, b) => a.created_at.localeCompare(b.created_at));
      running.sort((a, b) => (a.started_at ?? "").localeCompare(b.started_at ?? ""));
      return { ...q, running, queued };
    });
    if (FINAL.includes(job.status)) {
      setFinished((f) => [job, ...f.filter((j) => j.id !== job.id)].slice(0, 8));
    } else {
      setFinished((f) => f.filter((j) => j.id !== job.id));
    }
  }, []);

  useEffect(() => {
    void load();
    let es: EventSource | null = null;
    let poll: number | undefined;
    let reopen: number | undefined;
    let gone = false;

    // While the stream is down, read the queue every 3 s instead.
    const startPolling = () => {
      if (poll === undefined) poll = window.setInterval(load, 3000);
    };
    const stopPolling = () => {
      window.clearInterval(poll);
      poll = undefined;
    };

    const open = () => {
      es = new EventSource(`${ADMIN_API}/admin/queue/stream`, { withCredentials: true });
      // Live once the stream opens or, behind a proxy that holds the headers
      // back until the first bytes, once the first event or ping arrives.
      let up = false;
      const isUp = () => {
        if (gone || up) return;
        up = true;
        setLink("live");
        stopPolling();
        void load(); // catch up on what changed while the stream was away
      };
      es.onopen = isUp;
      es.addEventListener("ping", isUp);
      es.onerror = () => {
        if (gone) return;
        up = false;
        setLink("reconnecting");
        startPolling();
        // The browser retries by itself unless it gave up (CLOSED): then
        // open a new stream after a pause.
        if (es?.readyState === EventSource.CLOSED) {
          window.clearTimeout(reopen);
          reopen = window.setTimeout(open, 5000);
        }
      };
      es.addEventListener("job", (e) => {
        isUp();
        try {
          apply(JSON.parse((e as MessageEvent).data) as AdminJob);
        } catch {
          // a broken event: the next one or the next read fixes the view
        }
      });
    };
    open();

    // "ages" (started 2 min ago) stay current between events
    const t = window.setInterval(() => tick((n) => n + 1), 15000);
    return () => {
      gone = true;
      es?.close();
      stopPolling();
      window.clearTimeout(reopen);
      window.clearInterval(t);
    };
  }, [load, apply]);

  function changed(id: string, job: AdminJob | null) {
    if (job) apply(job);
    else {
      removed.current.add(id);
      setQueue((q) => q && { ...q, running: q.running.filter((j) => j.id !== id), queued: q.queued.filter((j) => j.id !== id) });
      setFinished((f) => f.filter((j) => j.id !== id));
    }
  }

  return (
    <>
      <div className="admin-title">
        <h1>Live queue</h1>
        <p className={`live live-${link}`} role="status">
          <i aria-hidden="true" />
          {link === "live" ? "Live" : link === "connecting" ? "Connecting…" : "Reconnecting, updating every 3 s"}
        </p>
      </div>

      {error && !queue ? (
        <Failed message={error} onRetry={load} />
      ) : !queue ? (
        <Loading what="the queue" />
      ) : (
        <>
          <section className="admin-card" aria-labelledby="running-h">
            <div className="admin-card-head">
              <h2 id="running-h">Running</h2>
              <p className="admin-meta">
                {queue.running.length} of {queue.max_jobs} slot{queue.max_jobs === 1 ? "" : "s"} in use
              </p>
            </div>
            {queue.running.length === 0 ? (
              <Empty>Nothing is running. New jobs start here as soon as they come in.</Empty>
            ) : (
              <ul className="qlist">
                {queue.running.map((j) => (
                  <li key={j.id} className="qjob">
                    <div className="qjob-main">
                      <Link href={`/admin/jobs/${encodeURIComponent(j.id)}`} className="qjob-name">
                        {jobName(j)}
                      </Link>
                      <p className="admin-meta">
                        <StatusPill status={j.status} /> {j.progress}%, started {when(j.started_at)}
                        {j.attempt > 1 && `, try ${j.attempt}`}
                      </p>
                      <Bar job={j} />
                    </div>
                    <JobActions job={j} onChange={(n) => changed(j.id, n)} compact />
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="admin-card" aria-labelledby="queued-h">
            <div className="admin-card-head">
              <h2 id="queued-h">Waiting</h2>
              <p className="admin-meta">{queue.queued.length === 0 ? "None" : `${queue.queued.length} in line`}</p>
            </div>
            {queue.queued.length === 0 ? (
              <Empty>No one is waiting.</Empty>
            ) : (
              <ol className="qlist">
                {queue.queued.map((j, i) => (
                  <li key={j.id} className="qjob">
                    <span className="qjob-pos" aria-label={`Number ${i + 1} in line`}>
                      {i + 1}
                    </span>
                    <div className="qjob-main">
                      <Link href={`/admin/jobs/${encodeURIComponent(j.id)}`} className="qjob-name">
                        {jobName(j)}
                      </Link>
                      <p className="admin-meta">Sent {when(j.created_at)}</p>
                    </div>
                    <JobActions job={j} onChange={(n) => changed(j.id, n)} compact />
                  </li>
                ))}
              </ol>
            )}
          </section>

          {finished.length > 0 && (
            <section className="admin-card" aria-labelledby="ended-h">
              <div className="admin-card-head">
                <h2 id="ended-h">Just ended</h2>
                <Link href="/admin/jobs" className="admin-meta">
                  All jobs
                </Link>
              </div>
              <ul className="qlist">
                {finished.map((j) => (
                  <li key={j.id} className="qjob">
                    <div className="qjob-main">
                      <Link href={`/admin/jobs/${encodeURIComponent(j.id)}`} className="qjob-name">
                        {jobName(j)}
                      </Link>
                      <p className="admin-meta">
                        <StatusPill status={j.status} />{" "}
                        {j.status === "failed" ? j.error : `${j.clip_count} clips in ${seconds(j.duration_sec)}`}
                      </p>
                    </div>
                    <JobActions job={j} onChange={(n) => changed(j.id, n)} compact />
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </>
  );
}
