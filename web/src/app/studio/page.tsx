import type { Metadata } from "next";
import Studio from "@/components/Studio";

export const metadata: Metadata = {
  title: "Studio | Off Beat",
};

export default function StudioPage() {
  return <Studio />;
}
