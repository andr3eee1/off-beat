import type { Metadata } from "next";
import JobDetailView from "@/components/admin/JobDetailView";

export const metadata: Metadata = { title: "Job" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <JobDetailView id={decodeURIComponent(id)} />;
}
