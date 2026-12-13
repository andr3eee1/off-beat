"use client";

import { useCallback, useEffect, useState } from "react";
import { adminFetch, bytes, errorText, seconds, type Stats } from "@/lib/admin";
import { Failed, Loading } from "./ui";

export default function StatsView() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [at, setAt] = useState<Date | null>(null);

  const load = useCallback(async () => {
    try {
      setStats(await adminFetch<Stats>("/admin/stats"));
      setAt(new Date());
      setError(null);
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    void load();
    const t = window.setInterval(load, 30000);
    return () => window.clearInterval(t);
  }, [load]);

  if (error && !stats) return <Failed message={error} onRetry={load} />;
  if (!stats) return <Loading what="stats" />;

  const disk = stats.storage_used_bytes + stats.disk_free_bytes;
  const usedPct = disk > 0 ? Math.round((stats.storage_used_bytes / disk) * 100) : 0;
  const failPct = stats.jobs_24h > 0 ? Math.round((stats.failed_24h / stats.jobs_24h) * 100) : 0;
  const lowDisk = stats.disk_free_bytes < 5e9;

  return (
    <>
      <div className="admin-title">
        <h1>Stats</h1>
        <p className="admin-meta">
          {at && `Updated ${at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}, every 30 s`}
        </p>
      </div>
      <section aria-labelledby="day-h">
        <h2 id="day-h" className="admin-h2">
          Last 24 hours
        </h2>
        <dl className="tiles">
          <div className="tile">
            <dt>Jobs</dt>
            <dd>{stats.jobs_24h}</dd>
          </div>
          <div className={`tile${stats.failed_24h > 0 ? " tile-bad" : ""}`}>
            <dt>Failed</dt>
            <dd>
              {stats.failed_24h}
              {stats.jobs_24h > 0 && <small> {failPct}% of jobs</small>}
            </dd>
          </div>
          <div className="tile">
            <dt>Average job</dt>
            <dd>{seconds(stats.avg_job_sec_24h)}</dd>
          </div>
          <div className="tile">
            <dt>In the queue now</dt>
            <dd>{stats.queue_length}</dd>
          </div>
        </dl>
      </section>
      <section aria-labelledby="server-h">
        <h2 id="server-h" className="admin-h2">
          Server
        </h2>
        <div className="admin-card">
          <div className="disk">
            <p>
              <strong>{bytes(stats.storage_used_bytes)}</strong> used by jobs, <strong>{bytes(stats.disk_free_bytes)}</strong>{" "}
              free
            </p>
            <div
              className={`bar${lowDisk ? " bar-bad" : ""}`}
              role="meter"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={usedPct}
              aria-label="Disk used by jobs"
            >
              <i style={{ width: `${usedPct}%` }} />
            </div>
            {lowDisk && <p className="error">Less than 5 GB free. Delete old jobs to make room.</p>}
          </div>
          <dl className="facts">
            <div>
              <dt>Jobs ever</dt>
              <dd>{stats.jobs_total}</dd>
            </div>
            <div>
              <dt>GPU</dt>
              <dd>{stats.gpu ? stats.gpu.name : "None, rendering on the CPU"}</dd>
            </div>
            <div>
              <dt>Up for</dt>
              <dd>{seconds(stats.uptime_sec)}</dd>
            </div>
            <div>
              <dt>Version</dt>
              <dd className="job-id">{stats.version}</dd>
            </div>
          </dl>
        </div>
      </section>
    </>
  );
}
