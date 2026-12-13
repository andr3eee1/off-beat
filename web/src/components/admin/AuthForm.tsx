"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AdminError, adminFetch, errorText, type AdminUser } from "@/lib/admin";

// Only ever go back to a page of the admin area after logging in.
function safeNext(next: string | null): string {
  return next && next.startsWith("/admin") && !next.startsWith("//") ? next : "/admin";
}

function loginMessage(err: unknown): string {
  if (err instanceof AdminError && err.code === "too_many_tries") {
    const min = err.retryAfter ? Math.ceil(err.retryAfter / 60) : null;
    return `Too many tries. Wait ${min ? `${min} minute${min === 1 ? "" : "s"}` : "a few minutes"} and try again.`;
  }
  return errorText(err);
}

export default function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState(params.get("code") ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Already logged in: straight to the dashboard.
  useEffect(() => {
    const ctl = new AbortController();
    adminFetch<{ user: AdminUser }>("/auth/me", { signal: ctl.signal }).then(
      () => router.replace(next),
      () => {},
    );
    return () => ctl.abort();
  }, [router, next]);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") {
        await adminFetch("/auth/login", { method: "POST", json: { email: email.trim(), password } });
      } else {
        await adminFetch("/auth/register", {
          method: "POST",
          json: { email: email.trim(), name: name.trim(), password, invite_code: code.trim() },
        });
      }
      router.replace(next);
    } catch (err) {
      setError(mode === "login" ? loginMessage(err) : errorText(err));
      setBusy(false);
    }
  }

  const register = mode === "register";
  return (
    <main className="admin admin-center">
      <form className="auth" onSubmit={onSubmit} noValidate={false}>
        <p className="logo auth-logo">
          <span className="logo-mark" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
          </span>
          Off Beat <span className="admin-tag">admin</span>
        </p>
        <h1>{register ? "Create your admin account" : "Log in"}</h1>
        {register && <p className="auth-lede">You need an invite code from another admin.</p>}

        <label className="field">
          <span>Email</span>
          <input
            type="email"
            name="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        {register && (
          <label className="field">
            <span>Name</span>
            <input
              type="text"
              name="name"
              autoComplete="name"
              required
              maxLength={100}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
        )}
        <label className="field">
          <span>Password</span>
          <input
            type="password"
            name="password"
            autoComplete={register ? "new-password" : "current-password"}
            required
            minLength={register ? 10 : undefined}
            maxLength={200}
            aria-describedby={register ? "pw-hint" : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {register && (
            <small id="pw-hint" className="field-hint">
              At least 10 characters.
            </small>
          )}
        </label>
        {register && (
          <label className="field">
            <span>Invite code</span>
            <input
              type="text"
              name="invite_code"
              autoComplete="off"
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </label>
        )}

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="btn btn-primary btn-big" disabled={busy}>
          {busy ? (register ? "Creating the account…" : "Logging in…") : register ? "Create account" : "Log in"}
        </button>
        <p className="auth-switch">
          {register ? (
            <>
              Have an account? <Link href={`/admin/login?next=${encodeURIComponent(next)}`}>Log in</Link>
            </>
          ) : (
            <>
              Got an invite? <Link href="/admin/register">Create an account</Link>
            </>
          )}
        </p>
      </form>
    </main>
  );
}
