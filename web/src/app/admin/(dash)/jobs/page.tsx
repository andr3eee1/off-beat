import type { Metadata } from "next";
import { Suspense } from "react";
import JobsTable from "@/components/admin/JobsTable";

export const metadata: Metadata = { title: "Jobs" };

export default function Page() {
  return (
    <Suspense>
      <JobsTable />
    </Suspense>
  );
}
