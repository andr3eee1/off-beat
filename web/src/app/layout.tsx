import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Off Beat",
  description: "One track in, beat-synced clips out.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
