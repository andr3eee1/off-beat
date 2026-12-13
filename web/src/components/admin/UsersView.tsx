"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { copyText } from "@/lib/clipboard";
import { adminFetch, errorText, when, type AdminUser, type Invite } from "@/lib/admin";
import { useMe } from "./Shell";
import { Confirm, Empty, Failed, Loading } from "./ui";

export default function UsersView() {
  const me = useMe();
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [invites, setInvites] = useState<Invite[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rowError, setRowError] = useState<{ id: string; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [toDisable, setToDisable] = useState<AdminUser | null>(null);
  const [toRevoke, setToRevoke] = useState<Invite | null>(null);
  // What the dialogs name, kept while they close so the text doesn't blank out.
  const [lastUser, setLastUser] = useState<AdminUser | null>(null);
  const [lastInvite, setLastInvite] = useState<Invite | null>(null);
  useEffect(() => {
    if (toDisable) setLastUser(toDisable);
  }, [toDisable]);
  useEffect(() => {
    if (toRevoke) setLastInvite(toRevoke);
  }, [toRevoke]);
  const [email, setEmail] = useState("");
  const [made, setMade] = useState<Invite | null>(null);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    try {
      const [u, i] = await Promise.all([
        adminFetch<{ users: AdminUser[] }>("/admin/users"),
        adminFetch<{ invites: Invite[] }>("/admin/invites"),
      ]);
      setUsers(u.users);
      setInvites(i.invites);
      setError(null);
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function setDisabled(user: AdminUser, disabled: boolean) {
    setBusy(user.id);
    setRowError(null);
    try {
      const { user: next } = await adminFetch<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(user.id)}`, {
        method: "PATCH",
        json: { disabled },
      });
      setUsers((list) => (list ?? []).map((u) => (u.id === next.id ? next : u)));
      setToDisable(null);
    } catch (err) {
      setRowError({ id: user.id, text: errorText(err) });
      setToDisable(null);
    } finally {
      setBusy(null);
    }
  }

  async function invite(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy("invite");
    setInviteError(null);
    setCopied(false);
    try {
      const inv = await adminFetch<Invite>("/admin/invites", {
        method: "POST",
        json: email.trim() ? { email: email.trim() } : {},
      });
      setMade(inv);
      setEmail("");
      setInvites((list) => [inv, ...(list ?? [])]);
    } catch (err) {
      setInviteError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  async function revoke(inv: Invite) {
    setBusy(inv.code);
    try {
      await adminFetch(`/admin/invites/${encodeURIComponent(inv.code)}`, { method: "DELETE" });
      setInvites((list) => (list ?? []).filter((i) => i.code !== inv.code));
      if (made?.code === inv.code) setMade(null);
      setToRevoke(null);
    } catch (err) {
      setInviteError(errorText(err));
      setToRevoke(null);
    } finally {
      setBusy(null);
    }
  }

  const link = (code: string) => `${window.location.origin}/admin/register?code=${encodeURIComponent(code)}`;

  if (error && !users) return <Failed message={error} onRetry={load} />;
  if (!users || !invites) return <Loading what="users" />;

  return (
    <>
      <div className="admin-title">
        <h1>Users and invites</h1>
      </div>

      <section className="admin-card" aria-labelledby="users-h">
        <div className="admin-card-head">
          <h2 id="users-h">Admins</h2>
          <p className="admin-meta">{users.length}</p>
        </div>
        <ul className="ulist">
          {users.map((u) => {
            const self = u.id === me?.id;
            return (
              <li key={u.id} className={u.disabled ? "is-off" : undefined}>
                <div className="ulist-main">
                  <p className="qjob-name">
                    {u.name}
                    {self && <span className="admin-tag">you</span>}
                    {u.disabled && <span className="pill pill-bad">Disabled</span>}
                  </p>
                  <p className="admin-meta">
                    {u.email}, last in {when(u.last_login_at)}
                  </p>
                  {rowError?.id === u.id && <p className="error">{rowError.text}</p>}
                </div>
                {!self &&
                  (u.disabled ? (
                    <button type="button" className="btn btn-small" disabled={busy === u.id} onClick={() => setDisabled(u, false)}>
                      {busy === u.id ? "Enabling…" : "Enable"}
                    </button>
                  ) : (
                    <button type="button" className="btn btn-small btn-quiet" onClick={() => setToDisable(u)}>
                      Disable
                    </button>
                  ))}
              </li>
            );
          })}
        </ul>
      </section>

      <section className="admin-card" aria-labelledby="inv-h">
        <div className="admin-card-head">
          <h2 id="inv-h">Invites</h2>
          <p className="admin-meta">Each works once, for 7 days</p>
        </div>
        <form className="invite-form" onSubmit={invite}>
          <label className="field">
            <span>Email (optional)</span>
            <input
              type="email"
              placeholder="Only this person can use it"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <button type="submit" className="btn btn-primary" disabled={busy === "invite"}>
            {busy === "invite" ? "Creating…" : "Create invite"}
          </button>
        </form>
        {inviteError && (
          <p className="error" role="alert">
            {inviteError}
          </p>
        )}
        {made && (
          <div className="invite-made" role="status">
            <p>
              Invite created{made.email ? ` for ${made.email}` : ""}. Send this link; it works until{" "}
              {new Date(made.expires_at).toLocaleDateString("en-GB", { day: "numeric", month: "long" })}.
            </p>
            <div className="invite-link">
              <code>{link(made.code)}</code>
              <button
                type="button"
                className="btn btn-small"
                onClick={async () => setCopied(await copyText(link(made.code)))}
              >
                {copied ? "Copied" : "Copy link"}
              </button>
            </div>
          </div>
        )}
        {invites.length === 0 ? (
          <Empty>No open invites.</Empty>
        ) : (
          <ul className="ulist">
            {invites.map((i) => (
              <li key={i.code}>
                <div className="ulist-main">
                  <p className="job-id">{i.code}</p>
                  <p className="admin-meta">
                    {i.email ?? "Anyone"}, by {i.created_by}, ends{" "}
                    {new Date(i.expires_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}
                  </p>
                </div>
                <button type="button" className="btn btn-small btn-quiet" onClick={() => setToRevoke(i)}>
                  Revoke
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <Confirm
        open={toDisable !== null}
        title="Disable this admin?"
        body={`${lastUser?.name ?? ""} (${lastUser?.email ?? ""}) is logged out and can't log in until someone enables the account again.`}
        action="Disable"
        danger
        busy={busy === toDisable?.id}
        onConfirm={() => toDisable && setDisabled(toDisable, true)}
        onClose={() => setToDisable(null)}
      />
      <Confirm
        open={toRevoke !== null}
        title="Revoke this invite?"
        body={`${lastInvite?.code ?? ""} stops working${lastInvite?.email ? ` for ${lastInvite.email}` : ""}.`}
        action="Revoke"
        danger
        busy={busy === toRevoke?.code}
        onConfirm={() => toRevoke && revoke(toRevoke)}
        onClose={() => setToRevoke(null)}
      />
    </>
  );
}
