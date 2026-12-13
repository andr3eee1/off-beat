import { NextResponse } from "next/server";
import type { JobStatus } from "@/lib/types";

// Mock of `POST /jobs` from contracts/api.md. Validates the same fields and
// answers 202 with a queued job, like the real API will.
export async function POST(request: Request) {
  const form = await request.formData();
  const audio = form.get("audio");
  const media = form.getAll("media").filter((m) => m instanceof File);

  if (!(audio instanceof File)) {
    return NextResponse.json({ detail: "audio file is required" }, { status: 422 });
  }
  if (media.length === 0) {
    return NextResponse.json({ detail: "at least one media file is required" }, { status: 422 });
  }
  // Optional poster (#160): one .jpg, .png or .webp, kept apart from the media.
  const poster = form.get("poster");
  if (poster !== null && !(poster instanceof File && /\.(jpe?g|png|webp)$/i.test(poster.name))) {
    return NextResponse.json({ detail: "poster must be a .jpg, .png or .webp image" }, { status: 422 });
  }

  // Optional subtitles switch (#225): "true" (default) or "false". With
  // "false" the id says so, and the finished job has no lyric clips.
  const subtitles = form.get("subtitles");
  if (subtitles !== null && subtitles !== "true" && subtitles !== "false") {
    return NextResponse.json({ detail: "subtitles must be true or false" }, { status: 422 });
  }

  const job: JobStatus = {
    id: `job_mock_${Date.now().toString(36)}${subtitles === "false" ? "_ns" : ""}`,
    status: "queued",
    progress: 0,
    error: null,
    clips: [],
    calendar: [],
    export_zip_url: null,
  };
  return NextResponse.json(job, { status: 202 });
}
