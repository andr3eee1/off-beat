import type { Metadata } from "next";
import LiveQueue from "@/components/admin/LiveQueue";

export const metadata: Metadata = { title: "Live queue" };

export default function Page() {
  return <LiveQueue />;
}
