"use client";

import { useCallback, useEffect, useState } from "react";
import { adminFetch, errorText, type AuditAction, type AuditEntry, type Page } from "@/lib/admin";
import { Empty, Failed, Loading } from "./ui";

const ACTION: Record<AuditAction, string> = {
  login: "Logged in",
  login_failed: "Failed login",
  logout: "Logged out",
  register: "Registered",
  invite_created: "Created an invite",
  invite_revoked: "Revoked an invite",
  user_disabled: "Disabled an admin",
  user_enabled: "Enabled an admin",
  job_cancelled: "Cancelled a job",
  job_retried: "Retried a job",
  job_deleted: "Deleted a job",
  user_promoted: "Made someone an admin",
  user_demoted: "Made an admin a user",
  password_changed: "Changed their password",
  password_reset: "Reset a password",
};

const fullTime = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });

export default function AuditView() {
  const [items, setItems] = useState<AuditEntry[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [more, setMore] = useState(false);

  const fetchPage = useCallback(async (after: string | null) => {
    const s = new URLSearchParams({ limit: "100" });
    if (after) s.set("cursor", after);
    return adminFetch<Page<AuditEntry>>(`/admin/audit?${s}`);
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      const page = await fetchPage(null);
      setItems(page.items);
      setCursor(page.next_cursor);
    } catch (err) {
      setError(errorText(err));
    }
  }, [fetchPage]);

  useEffect(() => {
    void load();
  }, [load]);

  async function loadMore() {
    if (!cursor) return;
    setMore(true);
    try {
      const page = await fetchPage(cursor);
      setItems((i) => [...(i ?? []), ...page.items]);
      setCursor(page.next_cursor);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setMore(false);
    }
  }

  return (
    <>
      <div className="admin-title">
        <h1>Audit log</h1>
        <p className="admin-meta">Who did what, newest first</p>
      </div>
      {error && !items ? (
        <Failed message={error} onRetry={load} />
      ) : !items ? (
        <Loading what="the log" />
      ) : items.length === 0 ? (
        <Empty>Nothing logged yet.</Empty>
      ) : (
        <div className="admin-card table-wrap">
          <table className="jobs audit">
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Who</th>
                <th scope="col">What</th>
                <th scope="col">On</th>
                <th scope="col">From</th>
              </tr>
            </thead>
            <tbody>
              {items.map((a, n) => (
                <tr key={`${a.at}-${n}`} className={a.action === "login_failed" ? "is-warn" : undefined}>
                  <td className="nowrap">
                    <time dateTime={a.at}>{fullTime(a.at)}</time>
                  </td>
                  <td>{a.user_email ?? "–"}</td>
                  <td>{ACTION[a.action] ?? a.action}</td>
                  <td className="job-id">{a.target ?? "–"}</td>
                  <td className="job-id">{a.ip ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {error && <p className="error">{error}</p>}
          {cursor && (
            <button type="button" className="btn more" onClick={loadMore} disabled={more}>
              {more ? "Loading…" : "Show older entries"}
            </button>
          )}
        </div>
      )}
    </>
  );
}
