"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { AdminError, adminFetch, errorText, type AdminUser } from "@/lib/admin";
import ThemeToggle from "../ThemeToggle";
import { Failed, Loading } from "./ui";

const Me = createContext<AdminUser | null>(null);
export const useMe = () => useContext(Me);

const NAV = [
  { href: "/admin", label: "Live queue" },
  { href: "/admin/jobs", label: "Jobs" },
  { href: "/admin/stats", label: "Stats" },
  { href: "/admin/users", label: "Users and invites" },
  { href: "/admin/audit", label: "Audit log" },
];

// The logged-in admin area: checks the session first (no session goes to the
// login page and comes back here after), then the header, nav and the page.
export default function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const [me, setMe] = useState<AdminUser | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [leaving, setLeaving] = useState(false);

  const check = useCallback(async () => {
    setProblem(null);
    try {
      const { user } = await adminFetch<{ user: AdminUser }>("/auth/me");
      setMe(user);
    } catch (err) {
      if (err instanceof AdminError && err.code === "no_session") {
        const here = `${window.location.pathname}${window.location.search}`;
        router.replace(`/admin/login?next=${encodeURIComponent(here)}`);
        return;
      }
      setProblem(errorText(err));
    }
  }, [router]);

  useEffect(() => {
    void check();
  }, [check]);

  async function logout() {
    setLeaving(true);
    try {
      await adminFetch("/auth/logout", { method: "POST" });
    } catch {
      // the session is gone either way once we leave
    }
    router.replace("/admin/login");
  }

  if (problem) {
    return (
      <main className="admin admin-center">
        <Failed message={problem} onRetry={check} />
      </main>
    );
  }
  if (!me) {
    return (
      <main className="admin admin-center">
        <Loading what="your session" />
      </main>
    );
  }

  return (
    <Me.Provider value={me}>
      <header className="admin-head">
        <Link href="/admin" className="logo" aria-label="Off Beat admin home">
          <span className="logo-mark" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
          </span>
          Off Beat <span className="admin-tag">admin</span>
        </Link>
        <nav aria-label="Admin" className="admin-nav">
          <ul>
            {NAV.map((n) => {
              const on = n.href === "/admin" ? path === "/admin" : path.startsWith(n.href);
              return (
                <li key={n.href}>
                  <Link href={n.href} aria-current={on ? "page" : undefined}>
                    {n.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <div className="admin-me">
          <ThemeToggle />
          <span className="admin-name" title={me.email}>
            {me.name}
          </span>
          <button type="button" className="btn" onClick={logout} disabled={leaving}>
            {leaving ? "Logging out…" : "Log out"}
          </button>
        </div>
      </header>
      <main className="admin">{children}</main>
    </Me.Provider>
  );
}
