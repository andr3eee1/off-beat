import type { Metadata } from "next";
import AuditView from "@/components/admin/AuditView";

export const metadata: Metadata = { title: "Audit log" };

export default function Page() {
  return <AuditView />;
}
