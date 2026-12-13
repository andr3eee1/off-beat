"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { useAccount } from "./AccountProvider";

// "Log in" when logged out; when logged in, the user's name (and a badge for
// admins) opening a small menu: My account, Admin dashboard, Log out.
export default function AccountMenu() {
  const { user, ready, logout } = useAccount();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const menuId = useId();

  // Close on a click elsewhere, on Escape (focus back on the button), and
  // when the page changes.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  useEffect(() => setOpen(false), [path]);

  // Keeps the header the same width while the session is checked.
  if (!ready) return <span className="account-slot" aria-hidden="true" />;

  if (!user) {
    const here = path && path !== "/" && path !== "/login" && path !== "/register" ? `?next=${encodeURIComponent(path)}` : "";
    return (
      <Link href={`/login${here}`} className="btn login-btn">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="12" cy="8" r="4" />
          <path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6" />
        </svg>
        <span className="login-text">Log in</span>
      </Link>
    );
  }

  async function out() {
    setLeaving(true);
    // Pages that need an account go home; the others just show "Log in".
    const protectedPage = path?.startsWith("/account") || path?.startsWith("/admin");
    await logout(protectedPage ? "/" : undefined);
    if (!protectedPage) {
      setLeaving(false);
      setOpen(false);
    }
  }

  const admin = user.role === "admin";
  return (
    <div className="account-menu" ref={box}>
      <button
        ref={button}
        type="button"
        className="account-button"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="account-initial" aria-hidden="true">
          {user.name.trim().charAt(0).toUpperCase() || "?"}
        </span>
        <span className="account-name">{user.name}</span>
        {admin && <span className="role-badge">admin</span>}
        <svg className="account-chevron" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M6 9l6 6 6-6" />
        </svg>
        <span className="sr-only">, account menu</span>
      </button>
      {open && (
        <div className="account-pop" id={menuId}>
          <p className="account-who">
            <strong>{user.name}</strong>
            <span>{user.email}</span>
          </p>
          <ul>
            <li>
              <Link href="/account">My account</Link>
            </li>
            {admin && (
              <li>
                <Link href="/admin">Admin dashboard</Link>
              </li>
            )}
            <li>
              <button type="button" onClick={out} disabled={leaving}>
                {leaving ? "Logging out…" : "Log out"}
              </button>
            </li>
          </ul>
        </div>
      )}
    </div>
  );
}
