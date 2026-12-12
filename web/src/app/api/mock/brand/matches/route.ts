import { NextResponse } from "next/server";
import type { BrandMatchCreated } from "@/lib/types";

const LENGTHS = ["30", "15", "6"];
const MAX_BRIEF = 2000;
const VIDEO = /\.(mp4|mov)$/i;

// Mock of `POST /brand/matches` from contracts/api.md: a brief, a length and an
// optional ad video in, the id of the started match out.
//
// The id carries what `GET /brand/matches/{id}` needs to play the match back:
// when it started, the length, whether an ad video came with it, and how it
// should end. Put "[empty]" or "[fail]" in the brief to see the screen for
// "no track fits" or a failed match.
export async function POST(request: Request) {
  const form = await request.formData();
  const brief = form.get("brief");
  const length = form.get("length");
  const adVideo = form.get("ad_video");

  if (typeof brief !== "string" || !brief.trim()) {
    return NextResponse.json({ detail: "brief is required" }, { status: 422 });
  }
  if (brief.length > MAX_BRIEF) {
    return NextResponse.json({ detail: `brief is longer than ${MAX_BRIEF} characters` }, { status: 422 });
  }
  if (typeof length !== "string" || !LENGTHS.includes(length)) {
    return NextResponse.json({ detail: "length must be 30, 15 or 6" }, { status: 422 });
  }
  if (adVideo !== null && !(adVideo instanceof File && VIDEO.test(adVideo.name))) {
    return NextResponse.json({ detail: "ad_video must be an .mp4 or .mov file" }, { status: 422 });
  }

  const video = adVideo instanceof File ? "v" : "";
  const end = brief.includes("[fail]") ? "f" : brief.includes("[empty]") ? "e" : "";
  const created: BrandMatchCreated = {
    match_id: `match_mock_${Date.now().toString(36)}_${length}${video}${end}`,
  };
  return NextResponse.json(created, { status: 202 });
}
