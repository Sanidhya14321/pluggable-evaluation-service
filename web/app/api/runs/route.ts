/**
 * POST /api/runs: the /evaluate page starts a run, forwarded to evalcore with the signed-in
 * user's token. evalcore enforces the runner role (403), the target allow-list and SSRF guard
 * (400) and its own rate limits (429). CSRF: same-origin only.
 */
import { RunInput, startRun } from "@/lib/run-actions";
import { sameOrigin } from "@/lib/same-origin";

// Vercel caps function duration by plan (900 was refused at deploy: invalid_max_duration). A
// longer run is not lost: evalcore finishes and stores it after this request stops waiting.
export const maxDuration = 300;

export async function POST(req: Request): Promise<Response> {
  if (!sameOrigin(req)) return Response.json({ ok: false, error: "cross-origin request refused" }, { status: 403 });
  const text = await req.text();
  if (text.length > 10_000) return Response.json({ ok: false, error: "request too large" }, { status: 413 });
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return Response.json({ ok: false, error: "body must be JSON" }, { status: 400 });
  }
  const body = RunInput.safeParse(raw);
  if (!body.success) {
    return Response.json({ ok: false, error: "invalid request: plugin, set, an http(s) target URL and a target version are required" }, { status: 400 });
  }
  const result = await startRun(body.data);
  return Response.json(result, { status: result.status });
}
