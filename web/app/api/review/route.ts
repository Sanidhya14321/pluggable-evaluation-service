/**
 * POST /api/review: the review queue's writes (approve, reject, edit, publish), forwarded to
 * evalcore with the signed-in user's token. evalcore enforces the reviewer role (403) and
 * takes reviewed_by from the token. CSRF: same-origin only (Origin must match) and the session
 * cookie is SameSite=Lax, so a cross-site form cannot carry it.
 */
import { z } from "zod";

import { editCase, publishSet, reviewCases } from "@/lib/review-actions";

const Body = z.discriminatedUnion("action", [
  z.object({ action: z.enum(["approve", "reject"]), name: z.string(), case_ids: z.array(z.string()) }).strict(),
  z.object({ action: z.literal("edit"), name: z.string(), case_id: z.string(), input: z.unknown(), expected: z.unknown() }).strict(),
  z.object({ action: z.literal("publish"), name: z.string() }).strict(),
]);

function sameOrigin(req: Request): boolean {
  const origin = req.headers.get("origin");
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host");
  if (!origin || !host) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

export async function POST(req: Request): Promise<Response> {
  if (!sameOrigin(req)) return Response.json({ ok: false, error: "cross-origin request refused" }, { status: 403 });
  const text = await req.text();
  if (text.length > 200_000) return Response.json({ ok: false, error: "request too large" }, { status: 413 });
  let body;
  try {
    body = Body.parse(JSON.parse(text));
  } catch {
    return Response.json({ ok: false, error: "invalid request" }, { status: 400 });
  }
  let result;
  try {
    result =
      body.action === "publish"
        ? await publishSet(body.name)
        : body.action === "edit"
          ? await editCase(body.name, body.case_id, body.input, body.expected)
          : await reviewCases(body.name, body.case_ids, body.action);
  } catch {
    return Response.json({ ok: false, error: "invalid request" }, { status: 400 });
  }
  return Response.json(result, { status: result.status });
}
