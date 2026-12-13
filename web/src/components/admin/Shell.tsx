"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import type { AdminUser } from "@/lib/admin";
import AccountMenu from "../account/AccountMenu";
import { useAccount } from "../account/AccountProvider";
import SiteHeader from "../SiteHeader";
import ThemeToggle from "../ThemeToggle";
import { Failed, Loading } from "./ui";

export const useMe = (): AdminUser | null => useAccount().user;

const NAV = [
  { href: "/admin", label: "Live queue" },
  { href: "/admin/jobs", label: "Jobs" },
  { href: "/admin/stats", label: "Stats" },
  { href: "/admin/users", label: "Users and invites" },
  { href: "/admin/audit", label: "Audit log" },
];

// The admin dashboard, inside an admin's account. Logged out goes to the one
// login page and comes back here after; a logged-in `user` sees "no access".
export default function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const { user, ready, problem, refresh } = useAccount();

  useEffect(() => {
    if (ready && !user && !problem) {
      const here = `${window.location.pathname}${window.location.search}`;
      router.replace(`/login?next=${encodeURIComponent(here)}`);
    }
  }, [ready, user, problem, router]);

  if (ready && problem && !user) {
    return (
      <main className="admin admin-center">
        <Failed message={problem} onRetry={() => void refresh()} />
      </main>
    );
  }
  if (!ready || !user) {
    return (
      <main className="admin admin-center">
        <Loading what="your session" />
      </main>
    );
  }
  if (user.role !== "admin") {
    return (
      <>
      <SiteHeader page="account" />
      <main className="admin admin-center no-access-page">
        <div className="no-access">
          <h1>No access</h1>
          <p>The admin dashboard is for admins. You&rsquo;re logged in as {user.email}, a regular account.</p>
          <div className="no-access-actions">
            <Link href="/account" className="btn btn-primary">
              Go to my account
            </Link>
            <Link href="/studio" className="btn">
              Make clips
            </Link>
          </div>
        </div>
      </main>
      </>
    );
  }

  return (
    <>
      <header className="admin-head">
        <Link href="/" className="logo" aria-label="Off Beat home">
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
          <AccountMenu />
        </div>
      </header>
      <main className="admin">{children}</main>
    </>
  );
}
