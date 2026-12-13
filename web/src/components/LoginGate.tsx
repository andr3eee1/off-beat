"use client";

import Link from "next/link";

// Making clips and brand matches needs an account (contracts/api.md). Logged
// out, the form below stays visible but locked, and this says what to do.
export default function LoginGate({ what }: { what: string }) {
  const next = encodeURIComponent("/studio");
  return (
    <div className="login-gate" role="note">
      <div>
        <p className="login-gate-title">Log in to {what}</p>
        <p className="login-gate-text">It&apos;s free. Your clips and matches are saved to your account.</p>
      </div>
      <div className="login-gate-actions">
        <Link href={`/login?next=${next}`} className="btn btn-primary">
          Log in
        </Link>
        <Link href={`/register?next=${next}`} className="btn">
          Create an account
        </Link>
      </div>
    </div>
  );
}

// After a 401 the session is gone: go log in, then come back to the studio.
export function goLogIn() {
  window.location.assign(`/login?next=${encodeURIComponent("/studio")}`);
}
