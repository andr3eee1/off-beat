// What the studio remembers about the last run, so the landing page can greet
// a returning artist. Stored in localStorage only; nothing leaves the browser.
export const LAST_SESSION_KEY = "offbeat:last";

export interface LastSession {
  artist?: string;
  at: number;
}

export function rememberSession(artist?: string) {
  try {
    const value: LastSession = { artist: artist || undefined, at: Date.now() };
    localStorage.setItem(LAST_SESSION_KEY, JSON.stringify(value));
  } catch {
    // Storage blocked: the landing page just shows the first-visit hero.
  }
}
