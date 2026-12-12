import { NextResponse } from "next/server";
import doneMatch from "../../../../../../../../contracts/mocks/brand_match.mock.json";
import type { BrandLength, BrandMatch, BrandMatchStage } from "@/lib/types";

// Mock of `GET /brand/matches/{id}` from contracts/api.md. The id made by the
// POST mock says when the match started, so each poll works out how far the
// fake match has got and walks every status (syncing only with an ad video)
// before landing on contracts/mocks/brand_match.mock.json.
// `match_mock_001` is always done, like on the API's own mock.

const STEPS: { stage: BrandMatchStage; ms: number; to: number; video?: boolean }[] = [
  { stage: "queued", ms: 1_000, to: 5 },
  { stage: "parsing_brief", ms: 2_000, to: 20 },
  { stage: "ranking", ms: 2_500, to: 55 },
  { stage: "cutting", ms: 2_000, to: 75 },
  { stage: "syncing", ms: 2_500, to: 90, video: true },
  { stage: "quoting", ms: 1_500, to: 99 },
];

const done = doneMatch as BrandMatch;

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (id === done.match_id) return NextResponse.json(done);

  const parts = /^match_mock_([0-9a-z]+)_(30|15|6)(v?)([ef]?)$/.exec(id);
  if (!parts) {
    return NextResponse.json({ detail: "match not found" }, { status: 404 });
  }
  const [, started, len, video, end] = parts;
  const length = Number(len) as BrandLength;
  const elapsed = Math.max(0, Date.now() - parseInt(started, 36));
  const parsed = { ...done.parsed_brief!, length };

  let at = 0;
  let from = 0;
  for (const step of STEPS) {
    if (step.video && !video) continue;
    if (elapsed < at + step.ms) {
      const match: BrandMatch = {
        match_id: id,
        status: step.stage,
        progress: Math.round(from + ((elapsed - at) / step.ms) * (step.to - from)),
        error: null,
        parsed_brief: ["queued", "parsing_brief"].includes(step.stage) ? null : parsed,
        results: [],
      };
      if (end === "f" && step.stage === "ranking") {
        match.status = "failed";
        match.error = "The catalogue could not be searched. Try the brief again in a minute.";
      }
      return NextResponse.json(match);
    }
    at += step.ms;
    from = step.to;
  }

  if (end === "f") {
    return NextResponse.json({
      match_id: id,
      status: "failed",
      progress: 55,
      error: "The catalogue could not be searched. Try the brief again in a minute.",
      parsed_brief: parsed,
      results: [],
    } satisfies BrandMatch);
  }

  // The contract mock's urls point at match_mock_001: point them at this match.
  const results =
    end === "e"
      ? []
      : done.results.map((t) => ({
          ...t,
          cuts: Object.fromEntries(
            Object.entries(t.cuts).map(([k, url]) => [k, url!.replace(done.match_id, id)]),
          ),
          synced_video_url: video && t.synced_video_url ? t.synced_video_url.replace(done.match_id, id) : null,
        }));
  const match: BrandMatch = { ...done, match_id: id, parsed_brief: parsed, results };
  return NextResponse.json(match);
}
