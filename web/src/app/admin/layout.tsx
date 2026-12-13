import type { Metadata } from "next";

// Not linked from the public pages and kept out of search engines.
export const metadata: Metadata = {
  title: { default: "Admin | Off Beat", template: "%s | Off Beat admin" },
  robots: { index: false, follow: false },
};

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <div className="admin-root">{children}</div>;
}
