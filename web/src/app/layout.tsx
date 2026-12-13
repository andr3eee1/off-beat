import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Gaegu, Instrument_Sans } from "next/font/google";
import AccountProvider from "@/components/account/AccountProvider";
import Stars from "@/components/Stars";
import "./globals.css";

const display = Bricolage_Grotesque({
  subsets: ["latin"],
  axes: ["opsz", "wdth"],
  variable: "--font-display",
  display: "swap",
});

// Handwriting, only for the few notes scribbled on the landing page.
const hand = Gaegu({
  subsets: ["latin"],
  weight: "700",
  variable: "--font-hand",
  display: "swap",
});

const body = Instrument_Sans({
  subsets: ["latin"],
  axes: ["wdth"],
  variable: "--font-body",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Off Beat",
  description: "Turn one track into ten beat-synced vertical clips, with captions and a posting plan.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#0f0f13" },
    { media: "(prefers-color-scheme: light)", color: "#f5f5f8" },
  ],
};

// Applies a theme the visitor picked before the first paint, so the page never
// flashes the other one. Without a saved choice the CSS follows the system.
const themeScript = `try{var t=localStorage.getItem("offbeat:theme");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${display.variable} ${body.variable} ${hand.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>
        <Stars />
        <AccountProvider>{children}</AccountProvider>
      </body>
    </html>
  );
}
