import { NextResponse } from "next/server";
import type { BrandMatchCreated } from "@/lib/types";

const LENGTHS = ["30", "15", "6"];

// Mock of `POST /brand/matches` from the SyncScout contract (#157): a brief,
// a length and an optional ad video in, the id of the started match out.
export async function POST(request: Request) {
  const form = await request.formData();
  const brief = form.get("brief");
  const length = form.get("length");
  const adVideo = form.get("ad_video");

  if (typeof brief !== "string" || !brief.trim()) {
    return NextResponse.json({ detail: "brief is required" }, { status: 422 });
  }
  if (typeof length !== "string" || !LENGTHS.includes(length)) {
    return NextResponse.json({ detail: "length must be 30, 15 or 6" }, { status: 422 });
  }
  if (adVideo !== null && !(adVideo instanceof File)) {
    return NextResponse.json({ detail: "ad_video must be a file" }, { status: 422 });
  }

  const created: BrandMatchCreated = { match_id: `match_mock_${Date.now().toString(36)}` };
  return NextResponse.json(created, { status: 202 });
}
