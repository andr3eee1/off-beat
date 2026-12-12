import { createContext, useContext } from "react";

// Same tokens as the website (web/src/app/globals.css), so the app and the
// site read as one product. Text contrast is at least 4.5:1 in both themes.
export const dark = {
  scheme: "dark" as "dark" | "light",
  bg: "#0f0f13",
  surface: "#1b1b22",
  surface2: "#24242d",
  line: "#2e2e39",
  text: "#f4f4f7",
  muted: "#a3a3b0",
  accent: "#8b7bff",
  accentText: "#b9adff",
  accentSoft: "rgba(139, 123, 255, 0.16)",
  onAccent: "#0f0f13",
  accent2: "#ff7a59",
  accent2Text: "#ffa48c",
  danger: "#ff6b81",
  tiktok: "#5ee6e0",
  reels: "#ff8fb1",
  stars: ["rgba(244, 244, 247, 0.6)", "#b9adff", "#ffa48c"],
};

export type Theme = typeof dark;

export const light: Theme = {
  scheme: "light",
  bg: "#f5f5f8",
  surface: "#ffffff",
  surface2: "#ececf2",
  line: "#dedee7",
  text: "#15151b",
  muted: "#5b5b69",
  accent: "#5b47e8",
  accentText: "#4a37d1",
  accentSoft: "rgba(91, 71, 232, 0.1)",
  onAccent: "#ffffff",
  accent2: "#e8573a",
  accent2Text: "#b83f25",
  danger: "#c8283f",
  tiktok: "#0b8783",
  reels: "#c2306a",
  stars: ["rgba(21, 21, 27, 0.5)", "#5b47e8", "#e8573a"],
};

// Font family names as registered in App.tsx.
export const font = {
  display: "Display",
  displayMedium: "DisplayMedium",
  body: "Body",
  bodyMedium: "BodyMedium",
  bodyBold: "BodyBold",
  hand: "Hand",
};

export const ThemeContext = createContext<{ t: Theme; toggle: () => void; reduceMotion: boolean }>({
  t: dark,
  toggle: () => {},
  reduceMotion: false,
});

export const useTheme = () => useContext(ThemeContext);
