import type { Metadata } from "next";
import StatsView from "@/components/admin/StatsView";

export const metadata: Metadata = { title: "Stats" };

export default function Page() {
  return <StatsView />;
}
