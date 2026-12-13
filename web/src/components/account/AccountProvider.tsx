"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { setAccountApi } from "@/lib/api";
import { AdminError, adminFetch, type User } from "@/lib/admin";

interface Account {
  // null: logged out (or the accounts API can't be reached).
  user: User | null;
  // false until the first check has answered.
  ready: boolean;
  // Set when the API answered something other than "logged in" or "logged out".
  problem: string | null;
  refresh: () => Promise<User | null>;
  setUser: (user: User | null) => void;
  // Ends the session. With `goTo`, loads that page fresh instead of
  // updating this one (used on pages that need an account, which would
  // otherwise send you to the login page first).
  logout: (goTo?: string) => Promise<void>;
}

const Ctx = createContext<Account>({
  user: null,
  ready: false,
  problem: null,
  refresh: async () => null,
  setUser: () => {},
  logout: async () => {},
});

export const useAccount = () => useContext(Ctx);

// Who is logged in, for every page: the header's account menu, the studio
// (jobs saved to the account), /account and the admin guard.
export default function AccountProvider({ children }: { children: ReactNode }) {
  const [user, setUserState] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const setUser = useCallback((next: User | null) => {
    setAccountApi(next !== null);
    setUserState(next);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const { user: me } = await adminFetch<{ user: User }>("/auth/me");
      setUser(me);
      setProblem(null);
      return me;
    } catch (err) {
      setUser(null);
      // Logged out or disabled is a normal answer; anything else is a problem
      // only pages that need an account show.
      const normal = err instanceof AdminError && (err.code === "no_session" || err.code === "account_disabled");
      setProblem(normal ? null : err instanceof Error ? err.message : "Can't check your session.");
      return null;
    } finally {
      setReady(true);
    }
  }, [setUser]);

  const logout = useCallback(
    async (goTo?: string) => {
      try {
        await adminFetch("/auth/logout", { method: "POST" });
      } catch {
        // the session is gone either way once we forget it here
      }
      if (goTo) window.location.assign(goTo);
      else setUser(null);
    },
    [setUser],
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return <Ctx.Provider value={{ user, ready, problem, refresh, setUser, logout }}>{children}</Ctx.Provider>;
}
