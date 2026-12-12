import { NextResponse } from "next/server";
import doneJob from "../../../../../../../contracts/mocks/job_status.mock.json";
import type { JobStage, JobStatus } from "@/lib/types";

// Mock of `GET /jobs/{id}` from contracts/api.md. The job id created by the
// POST mock carries its creation time, so each poll can work out how far the
// fake pipeline has got and walk through every stage before landing on the
// finished job from contracts/mocks/job_status.mock.json.

const TIMELINE: { stage: JobStage; until: number; from: number; to: number }[] = [
  { stage: "queued", until: 1_500, from: 0, to: 5 },
  { stage: "analyzing", until: 5_000, from: 5, to: 30 },
  { stage: "rendering", until: 11_000, from: 30, to: 85 },
  { stage: "generating_copy", until: 14_000, from: 85, to: 99 },
];

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const match = /^job_mock_([0-9a-z]+)$/.exec(id);
  if (!match) {
    return NextResponse.json({ detail: "job not found" }, { status: 404 });
  }

  const createdAt = parseInt(match[1], 36);
  const elapsed = Math.max(0, Date.now() - createdAt);

  let start = 0;
  for (const step of TIMELINE) {
    if (elapsed < step.until) {
      const ratio = (elapsed - start) / (step.until - start);
      const job: JobStatus = {
        id,
        status: step.stage,
        progress: Math.round(step.from + ratio * (step.to - step.from)),
        error: null,
        clips: [],
        calendar: [],
        export_zip_url: null,
      };
      return NextResponse.json(job);
    }
    start = step.until;
  }

  const job: JobStatus = {
    ...(doneJob as JobStatus),
    id,
    export_zip_url: `/jobs/${id}/export`,
  };
  return NextResponse.json(job);
}
