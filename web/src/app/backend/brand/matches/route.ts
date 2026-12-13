import { passUpload } from "@/lib/server/passUpload";

// Every other /backend address goes through the rewrite in next.config.ts.
export const dynamic = "force-dynamic";

export function POST(req: Request) {
  return passUpload(req, "/brand/matches");
}
