"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { safeNext } from "@/lib/account";
import { AdminError, adminFetch, errorText, type User } from "@/lib/admin";
import { useAccount } from "./AccountProvider";

function message(err: unknown, mode: "login" | "register"): string {
  if (err instanceof AdminError && err.code === "too_many_tries") {
    const min = err.retryAfter ? Math.ceil(err.retryAfter / 60) : null;
    const wait = min ? `${min} minute${min === 1 ? "" : "s"}` : "a while";
    return mode === "login"
      ? `Too many tries. Wait ${wait} and try again.`
      : `Too many new accounts from this network. Wait ${wait} and try again.`;
  }
  if (err instanceof AdminError && err.code === "email_taken") {
    return "There is already an account with this email. Log in instead.";
  }
  if (err instanceof AdminError && err.code === "invalid_invite") {
    return "This invite code doesn't work: it may be used, expired or for another email. Ask the admin for a new one, or leave the field empty.";
  }
  return errorText(err);
}

// One login and one register for everyone (contracts/api.md, section 8).
export default function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const params = useSearchParams();
  const { user, ready, setUser } = useAccount();
  const next = safeNext(params.get("next"));
  const codeFromLink = params.get("code") ?? "";
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState(codeFromLink);
  const [withCode, setWithCode] = useState(codeFromLink !== "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Already logged in: straight on.
  useEffect(() => {
    if (ready && user) router.replace(next);
  }, [ready, user, next, router]);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const answer =
        mode === "login"
          ? await adminFetch<{ user: User }>("/auth/login", { method: "POST", json: { email: email.trim(), password } })
          : await adminFetch<{ user: User }>("/auth/register", {
              method: "POST",
              json: {
                email: email.trim(),
                name: name.trim(),
                password,
                ...(withCode && code.trim() ? { invite_code: code.trim() } : {}),
              },
            });
      setUser(answer.user);
      router.replace(next);
    } catch (err) {
      setError(message(err, mode));
      setBusy(false);
    }
  }

  const register = mode === "register";
  const carry = params.get("next") ? `?next=${encodeURIComponent(next)}` : "";
  return (
    <main className="auth-page">
      <form className="auth" onSubmit={onSubmit} aria-describedby={error ? "auth-error" : undefined}>
        <h1>{register ? "Create your account" : "Log in"}</h1>
        <p className="auth-lede">
          {register
            ? "Keep every set of clips and every brand match in one place."
            : "Your clips and brand matches are in your account."}
        </p>

        <label className="field">
          <span>Email</span>
          <input
            type="email"
            name="email"
            autoComplete={register ? "email" : "username"}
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
        {register &&
          (withCode ? (
            <label className="field">
              <span>Admin invite code</span>
              <input
                type="text"
                name="invite_code"
                autoComplete="off"
                aria-describedby="code-hint"
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
              <small id="code-hint" className="field-hint">
                Optional. A code from an admin makes this an admin account.
              </small>
            </label>
          ) : (
            <button type="button" className="linklike auth-invite" onClick={() => setWithCode(true)}>
              I have an invite
            </button>
          ))}

        {error && (
          <p className="error" id="auth-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="btn btn-primary btn-big" disabled={busy}>
          {busy ? (register ? "Creating your account…" : "Logging in…") : register ? "Create account" : "Log in"}
        </button>
        <p className="auth-switch">
          {register ? (
            <>
              Have an account? <Link href={`/login${carry}`}>Log in</Link>
            </>
          ) : (
            <>
              New here? <Link href={`/register${carry}`}>Create an account</Link>
            </>
          )}
        </p>
      </form>
    </main>
  );
}
