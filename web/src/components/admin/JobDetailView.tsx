"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ADMIN_API, AdminError, adminFetch, errorText, FINAL, jobName, seconds, when, type AdminClip, type AdminJob, type JobDetail } from "@/lib/admin";
import JobActions from "./JobActions";
import { Bar, Empty, Failed, Loading, StatusPill } from "./ui";

// Clip URLs from the API are relative to the API (`/clips/...`): served here
// through the same /backend proxy, so they play with the session.
const media = (url: string) => (/^https?:/.test(url) ? url : `${ADMIN_API}${url.startsWith("/") ? "" : "/"}${url}`);

export default function JobDetailView({ id }: { id: string }) {
  const router = useRouter();
  const [job, setJob] = useState<JobDetail | null>(null);
  const [error, setError] = useState<{ text: string; gone: boolean } | null>(null);

  const load = useCallback(async () => {
    try {
      setJob(await adminFetch<JobDetail>(`/admin/jobs/${encodeURIComponent(id)}`));
      setError(null);
    } catch (err) {
      setError({ text: errorText(err), gone: err instanceof AdminError && err.code === "not_found" });
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  // Follow a job that is still going; stop once it ends.
  const running = job !== null && !FINAL.includes(job.status);
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(load, 3000);
    return () => window.clearInterval(t);
  }, [running, load]);

  function changed(next: AdminJob | null) {
    if (!next) router.replace("/admin/jobs");
    else void load();
  }

  if (error && !job) {
    return error.gone ? (
      <Empty>
        This job doesn&rsquo;t exist, or it was deleted. <Link href="/admin/jobs">Back to all jobs</Link>
      </Empty>
    ) : (
      <Failed message={error.text} onRetry={load} />
    );
  }
  if (!job) return <Loading what="the job" />;

  const stages = [
    ["Listening", job.stage_sec.analysis],
    ["Rendering", job.stage_sec.render],
    ["Captions", job.stage_sec.copy],
  ] as const;
  const total = stages.reduce((s, [, v]) => s + (v ?? 0), 0);

  return (
    <>
      <p className="crumbs">
        <Link href="/admin/jobs">Jobs</Link>
      </p>
      <div className="admin-title">
        <h1>{jobName(job)}</h1>
        <JobActions job={job} onChange={changed} />
      </div>

      <section className="admin-card job-sum" aria-label="Summary">
        <div className="job-sum-status">
          <StatusPill status={job.status} />
          {!FINAL.includes(job.status) && <Bar job={job} />}
          {job.status === "failed" && job.error && <p className="job-err">{job.error}</p>}
        </div>
        <dl className="facts">
          <div>
            <dt>Job id</dt>
            <dd className="job-id">{job.id}</dd>
          </div>
          <div>
            <dt>Sent by</dt>
            <dd>{job.owner ? job.owner.email : "Logged out, no account"}</dd>
          </div>
          <div>
            <dt>Kind</dt>
            <dd>{job.kind === "clips" ? "Artist clips" : "Brand match"}</dd>
          </div>
          <div>
            <dt>Sent</dt>
            <dd>{when(job.created_at)}</dd>
          </div>
          <div>
            <dt>Started</dt>
            <dd>{when(job.started_at)}</dd>
          </div>
          <div>
            <dt>Ended</dt>
            <dd>{when(job.finished_at)}</dd>
          </div>
          <div>
            <dt>Took</dt>
            <dd>{seconds(job.duration_sec)}</dd>
          </div>
          <div>
            <dt>Try</dt>
            <dd>{job.attempt}</dd>
          </div>
        </dl>
        {total > 0 && (
          <div className="stages">
            <p className="admin-meta">Time per stage</p>
            <div className="stage-bar" aria-hidden="true">
              {stages.map(([name, v]) => (v ? <i key={name} className={`stage-${name}`} style={{ flexGrow: v }} /> : null))}
            </div>
            <ul className="stage-keys">
              {stages.map(([name, v]) => (
                <li key={name}>
                  <i className={`stage-${name}`} aria-hidden="true" />
                  {name} <strong>{seconds(v)}</strong>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {job.clips.length > 0 && (
        <section className="admin-card" aria-labelledby="clips-h">
          <div className="admin-card-head">
            <h2 id="clips-h">Clips</h2>
            <p className="admin-meta">{job.clips.length}</p>
          </div>
          <ul className="aclips">
            {job.clips.map((c) => (
              <ClipItem key={c.id} clip={c} />
            ))}
          </ul>
        </section>
      )}

      <section className="logs" aria-label="Logs">
        {(["audio", "render"] as const).map((k) => (
          <div key={k} className="admin-card">
            <div className="admin-card-head">
              <h2>{k === "audio" ? "Audio log" : "Render log"}</h2>
              <p className="admin-meta">last {job.log_tail[k].length} lines</p>
            </div>
            {job.log_tail[k].length === 0 ? (
              <Empty>Nothing logged yet.</Empty>
            ) : (
              <pre className="log" tabIndex={0}>
                {job.log_tail[k].join("\n")}
              </pre>
            )}
          </div>
        ))}
      </section>
    </>
  );
}

const templateName = (t: string) => {
  const words = t.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
};

// One clip. A file that is gone (deleted, or never rendered) says so instead
// of a player that spins forever.
function ClipItem({ clip }: { clip: AdminClip }) {
  const [missing, setMissing] = useState(false);
  return (
    <li>
      {missing ? (
        <div className="aclip-missing">The clip file is missing on the server.</div>
      ) : (
        <video
          src={media(clip.url)}
          controls
          preload="metadata"
          playsInline
          onError={() => setMissing(true)}
          aria-label={`${templateName(clip.template)}, ${seconds(clip.duration_sec)}`}
        />
      )}
      <p className="aclip-t">
        {templateName(clip.template)} <span className="admin-meta">{seconds(clip.duration_sec)}</span>
      </p>
      <p className="aclip-c">{clip.caption}</p>
    </li>
  );
}
