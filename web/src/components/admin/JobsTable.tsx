"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { adminFetch, errorText, jobName, seconds, when, type AdminJob, type Page } from "@/lib/admin";
import JobActions from "./JobActions";
import { Empty, Failed, Loading, StatusPill } from "./ui";

const FILTERS = [
  { value: "", label: "All" },
  { value: "running", label: "Running" },
  { value: "queued", label: "Queued" },
  { value: "done", label: "Done" },
  { value: "failed", label: "Failed" },
];

// Every job, newest first. The filter and search live in the address, so a
// filtered list can be reloaded or shared with another admin.
export default function JobsTable() {
  const router = useRouter();
  const path = usePathname();
  const params = useSearchParams();
  const status = params.get("status") ?? "";
  const q = params.get("q") ?? "";
  const [search, setSearch] = useState(q);
  const [items, setItems] = useState<AdminJob[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const query = useCallback(
    (after: string | null) => {
      const s = new URLSearchParams({ limit: "50" });
      if (status) s.set("status", status);
      if (q) s.set("q", q);
      if (after) s.set("cursor", after);
      return `/admin/jobs?${s}`;
    },
    [status, q],
  );

  const load = useCallback(async () => {
    setItems(null);
    setError(null);
    try {
      const page = await adminFetch<Page<AdminJob>>(query(null));
      setItems(page.items);
      setCursor(page.next_cursor);
    } catch (err) {
      setError(errorText(err));
    }
  }, [query]);

  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => setSearch(q), [q]);

  async function loadMore() {
    if (!cursor) return;
    setMore(true);
    try {
      const page = await adminFetch<Page<AdminJob>>(query(cursor));
      setItems((i) => [...(i ?? []), ...page.items.filter((n) => !i?.some((o) => o.id === n.id))]);
      setCursor(page.next_cursor);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setMore(false);
    }
  }

  function go(next: { status?: string; q?: string }) {
    const s = new URLSearchParams();
    const st = next.status ?? status;
    const qq = next.q ?? q;
    if (st) s.set("status", st);
    if (qq) s.set("q", qq);
    router.replace(s.size ? `${path}?${s}` : path);
  }

  function onSearch(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    go({ q: search.trim() });
  }

  function changed(id: string, job: AdminJob | null) {
    setItems((list) => (list ?? []).flatMap((j) => (j.id !== id ? [j] : job ? [job] : [])));
  }

  return (
    <>
      <div className="admin-title">
        <h1>Jobs</h1>
      </div>
      <div className="jobs-tools">
        <div className="segmented" role="group" aria-label="Show">
          {FILTERS.map((f) => (
            <button
              key={f.value}
              type="button"
              aria-pressed={status === f.value}
              onClick={() => go({ status: f.value })}
            >
              {f.label}
            </button>
          ))}
        </div>
        <form className="jobs-search" role="search" onSubmit={onSearch}>
          <label className="sr-only" htmlFor="jobs-q">
            Search jobs
          </label>
          <input
            id="jobs-q"
            type="search"
            placeholder="Artist, track or job id"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <button type="submit" className="btn">
            Search
          </button>
        </form>
      </div>

      {error && !items ? (
        <Failed message={error} onRetry={load} />
      ) : !items ? (
        <Loading what="jobs" />
      ) : items.length === 0 ? (
        <Empty>
          {q || status ? (
            <>
              No jobs match.{" "}
              <button type="button" className="linklike" onClick={() => go({ status: "", q: "" })}>
                Show all jobs
              </button>
            </>
          ) : (
            "No jobs yet. They show up here once someone makes clips in the studio."
          )}
        </Empty>
      ) : (
        <div className="admin-card table-wrap">
          <table className="jobs">
            <thead>
              <tr>
                <th scope="col">Job</th>
                <th scope="col">Status</th>
                <th scope="col">Sent</th>
                <th scope="col" className="num">
                  Took
                </th>
                <th scope="col" className="num">
                  Clips
                </th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((j) => (
                <tr key={j.id}>
                  <td>
                    <Link href={`/admin/jobs/${encodeURIComponent(j.id)}`} className="qjob-name">
                      {jobName(j)}
                    </Link>
                    <span className="job-id">
                      {j.id}, {j.owner ? `by ${j.owner.email}` : "sent logged out"}
                    </span>
                    {j.status === "failed" && j.error && <span className="job-err">{j.error}</span>}
                  </td>
                  <td>
                    <StatusPill status={j.status} />
                    {j.status !== "done" && j.status !== "failed" && j.status !== "queued" && (
                      <span className="admin-meta"> {j.progress}%</span>
                    )}
                  </td>
                  <td className="nowrap">{when(j.created_at)}</td>
                  <td className="num nowrap">{seconds(j.duration_sec)}</td>
                  <td className="num">{j.kind === "clips" ? j.clip_count : "–"}</td>
                  <td>
                    <JobActions job={j} onChange={(n) => changed(j.id, n)} compact />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {error && <p className="error">{error}</p>}
          {cursor && (
            <button type="button" className="btn more" onClick={loadMore} disabled={more}>
              {more ? "Loading…" : "Show older jobs"}
            </button>
          )}
        </div>
      )}
    </>
  );
}
