"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  changePassword,
  getMyJobs,
  getMyMatches,
  jobLink,
  matchLink,
  renameAccount,
  type AccountJob,
  type AccountMatch,
} from "@/lib/account";
import { AdminError, errorText, when, type AdminJobStatus } from "@/lib/admin";
import { Empty, Failed, Loading, StatusPill } from "../admin/ui";
import { useAccount } from "./AccountProvider";

interface List<T> {
  items: T[] | null;
  cursor: string | null;
  error: string | null;
  more: boolean;
}

const fresh = <T,>(): List<T> => ({ items: null, cursor: null, error: null, more: false });

// A list that loads its first page, then older ones on demand.
function usePaged<T>(load: (cursor: string | null) => Promise<{ items: T[]; next_cursor: string | null }>, on: boolean) {
  const [list, setList] = useState<List<T>>(fresh);
  const first = useCallback(async () => {
    setList(fresh());
    try {
      const p = await load(null);
      setList({ items: p.items, cursor: p.next_cursor, error: null, more: false });
    } catch (err) {
      setList({ ...fresh<T>(), error: errorText(err) });
    }
  }, [load]);
  const older = useCallback(async () => {
    setList((l) => ({ ...l, more: true }));
    try {
      const p = await load(list.cursor);
      setList((l) => ({ items: [...(l.items ?? []), ...p.items], cursor: p.next_cursor, error: null, more: false }));
    } catch (err) {
      setList((l) => ({ ...l, error: errorText(err), more: false }));
    }
  }, [load, list.cursor]);
  useEffect(() => {
    if (on) void first();
  }, [on, first]);
  return { list, first, older };
}

const memberSince = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });

export default function AccountView() {
  const router = useRouter();
  const { user, ready, problem, refresh, setUser } = useAccount();
  const jobs = usePaged<AccountJob>(getMyJobs, !!user);
  const matches = usePaged<AccountMatch>(getMyMatches, !!user);

  const [name, setName] = useState("");
  const [nameState, setNameState] = useState<{ busy: boolean; msg: string | null; error: string | null }>({ busy: false, msg: null, error: null });
  const [pw, setPw] = useState({ current: "", next: "" });
  const [pwState, setPwState] = useState<{ busy: boolean; msg: string | null; error: string | null }>({ busy: false, msg: null, error: null });

  useEffect(() => {
    if (user) setName(user.name);
  }, [user]);

  useEffect(() => {
    if (ready && !user && !problem) router.replace("/login?next=%2Faccount");
  }, [ready, user, problem, router]);

  if (ready && problem && !user) return <Failed message={problem} onRetry={() => void refresh()} />;
  if (!ready || !user) return <Loading what="your account" />;

  async function saveName(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setNameState({ busy: true, msg: null, error: null });
    try {
      const { user: next } = await renameAccount(name.trim());
      setUser(next);
      setNameState({ busy: false, msg: "Name saved.", error: null });
    } catch (err) {
      setNameState({ busy: false, msg: null, error: errorText(err) });
    }
  }

  async function savePassword(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setPwState({ busy: true, msg: null, error: null });
    try {
      await changePassword(pw.current, pw.next);
      setPw({ current: "", next: "" });
      setPwState({ busy: false, msg: "Password changed. You were logged out everywhere else.", error: null });
    } catch (err) {
      const text =
        err instanceof AdminError && err.code === "wrong_password"
          ? "Your current password isn't right."
          : err instanceof AdminError && err.code === "too_many_tries"
            ? "Too many wrong passwords. Wait 15 minutes and try again."
            : errorText(err);
      setPwState({ busy: false, msg: null, error: text });
    }
  }

  const admin = user.role === "admin";
  const nameChanged = name.trim() !== user.name && name.trim().length > 0;

  return (
    <>
      <div className="account-head">
        <h1>{user.name}</h1>
        <p className="admin-meta">
          {user.email}
          {admin && <span className="role-badge">admin</span>}
        </p>
      </div>

      {admin && (
        <section className="admin-card account-admin" aria-labelledby="dash-h">
          <div>
            <h2 id="dash-h">Admin dashboard</h2>
            <p className="admin-meta">The live queue, every job, stats, users, invites and the audit log.</p>
          </div>
          <Link href="/admin" className="btn btn-primary">
            Open the dashboard
          </Link>
        </section>
      )}

      <section className="admin-card" aria-labelledby="clips-h">
        <div className="admin-card-head">
          <h2 id="clips-h">My clips</h2>
          <Link href="/studio" className="admin-meta">
            Make new clips
          </Link>
        </div>
        {jobs.list.error && !jobs.list.items ? (
          <Failed message={jobs.list.error} onRetry={jobs.first} />
        ) : !jobs.list.items ? (
          <Loading what="your clips" />
        ) : jobs.list.items.length === 0 ? (
          <Empty>
            No clips yet. <Link href="/studio">Make your first set in the studio</Link>; while you&rsquo;re logged in they&rsquo;re saved here.
          </Empty>
        ) : (
          <ul className="mylist">
            {jobs.list.items.map((j) => (
              <li key={j.id}>
                <div className="mylist-main">
                  <Link href={jobLink(j.id)} className="qjob-name">
                    {[j.artist_name, j.track_title].filter(Boolean).join(" – ") || "Untitled track"}
                  </Link>
                  <p className="admin-meta">
                    <StatusPill status={j.status as AdminJobStatus} />{" "}
                    {[j.status === "done" ? `${j.clip_count} clips` : j.status === "failed" ? null : `${j.progress}%`, when(j.created_at)]
                      .filter(Boolean)
                      .join(", ")}
                  </p>
                </div>
                <Link href={jobLink(j.id)} className="btn btn-small">
                  {j.status === "done" ? "Open clips" : "Open"}
                </Link>
              </li>
            ))}
          </ul>
        )}
        {jobs.list.items && jobs.list.error && <p className="error">{jobs.list.error}</p>}
        {jobs.list.cursor && (
          <button type="button" className="btn more" onClick={jobs.older} disabled={jobs.list.more}>
            {jobs.list.more ? "Loading…" : "Show older clips"}
          </button>
        )}
      </section>

      <section className="admin-card" aria-labelledby="matches-h">
        <div className="admin-card-head">
          <h2 id="matches-h">My brand matches</h2>
        </div>
        {matches.list.error && !matches.list.items ? (
          <Failed message={matches.list.error} onRetry={matches.first} />
        ) : !matches.list.items ? (
          <Loading what="your brand matches" />
        ) : matches.list.items.length === 0 ? (
          <Empty>No brand matches yet. In the studio, pick Brand match and describe the ad.</Empty>
        ) : (
          <ul className="mylist">
            {matches.list.items.map((m) => (
              <li key={m.id}>
                <div className="mylist-main">
                  <Link href={matchLink(m.id)} className="qjob-name mylist-brief">
                    {m.brief}
                  </Link>
                  <p className="admin-meta">
                    <StatusPill status={m.status as AdminJobStatus} />{" "}
                    {[`${m.length} s cut`, m.status === "done" ? `${m.track_count} track${m.track_count === 1 ? "" : "s"}` : null, when(m.created_at)]
                      .filter(Boolean)
                      .join(", ")}
                  </p>
                </div>
                <Link href={matchLink(m.id)} className="btn btn-small">
                  Open
                </Link>
              </li>
            ))}
          </ul>
        )}
        {matches.list.items && matches.list.error && <p className="error">{matches.list.error}</p>}
        {matches.list.cursor && (
          <button type="button" className="btn more" onClick={matches.older} disabled={matches.list.more}>
            {matches.list.more ? "Loading…" : "Show older matches"}
          </button>
        )}
      </section>

      <section className="admin-card" aria-labelledby="profile-h">
        <div className="admin-card-head">
          <h2 id="profile-h">Profile</h2>
        </div>
        <dl className="facts facts-wide">
          <div>
            <dt>Email</dt>
            <dd>{user.email}</dd>
          </div>
          <div>
            <dt>Role</dt>
            <dd>{admin ? "Admin" : "User"}</dd>
          </div>
          <div>
            <dt>Member since</dt>
            <dd>{memberSince(user.created_at)}</dd>
          </div>
        </dl>
        <form className="inline-form" onSubmit={saveName}>
          <label className="field">
            <span>Name</span>
            <input
              type="text"
              autoComplete="name"
              required
              maxLength={100}
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setNameState({ busy: false, msg: null, error: null });
              }}
            />
          </label>
          <button type="submit" className="btn" disabled={!nameChanged || nameState.busy}>
            {nameState.busy ? "Saving…" : "Save name"}
          </button>
        </form>
        {nameState.msg && (
          <p className="ok-note" role="status">
            {nameState.msg}
          </p>
        )}
        {nameState.error && (
          <p className="error" role="alert">
            {nameState.error}
          </p>
        )}
      </section>

      <section className="admin-card" aria-labelledby="pw-h">
        <div className="admin-card-head">
          <h2 id="pw-h">Password</h2>
        </div>
        <form className="inline-form" onSubmit={savePassword}>
          <label className="field">
            <span>Current password</span>
            <input
              type="password"
              autoComplete="current-password"
              required
              value={pw.current}
              onChange={(e) => setPw((p) => ({ ...p, current: e.target.value }))}
            />
          </label>
          <label className="field">
            <span>New password</span>
            <input
              type="password"
              autoComplete="new-password"
              required
              minLength={10}
              maxLength={200}
              aria-describedby="new-pw-hint"
              value={pw.next}
              onChange={(e) => setPw((p) => ({ ...p, next: e.target.value }))}
            />
            <small id="new-pw-hint" className="field-hint">
              At least 10 characters. Other devices get logged out.
            </small>
          </label>
          <button type="submit" className="btn" disabled={pwState.busy}>
            {pwState.busy ? "Changing…" : "Change password"}
          </button>
        </form>
        {pwState.msg && (
          <p className="ok-note" role="status">
            {pwState.msg}
          </p>
        )}
        {pwState.error && (
          <p className="error" role="alert">
            {pwState.error}
          </p>
        )}
      </section>
    </>
  );
}
