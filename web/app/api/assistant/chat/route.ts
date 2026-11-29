import { z } from "zod";

import { ChatBody, assistantUrl, jsonError } from "@/lib/assistant";

// Authentication and rate limits on this proxy arrive in Part 6 steps 3–4 (docs/SECURITY.md).
const Upstream = z.object({
  choices: z.array(z.object({ message: z.object({ content: z.string() }) })).min(1),
  x_trace_id: z.string().nullable().optional(),
  x_session_id: z.string().nullable().optional(),
});

export async function POST(req: Request): Promise<Response> {
  const text = await req.text();
  if (text.length > 200_000) return jsonError(413, "request too large");
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return jsonError(400, "body must be JSON");
  }
  const body = ChatBody.safeParse(raw);
  if (!body.success) return jsonError(400, "invalid request: up to 30 user/assistant messages of at most 4,000 characters");
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (body.data.session_id) headers["x-session-id"] = body.data.session_id;
  let res: Response;
  try {
    res = await fetch(`${assistantUrl()}/v1/chat/completions`, {
      method: "POST",
      headers,
      body: JSON.stringify({ model: "northwind-assistant", messages: body.data.messages }),
      signal: AbortSignal.timeout(60_000),
      redirect: "error",
      cache: "no-store",
    });
  } catch {
    return jsonError(502, "the assistant is unreachable");
  }
  if (!res.ok) return jsonError(res.status === 400 ? 400 : 502, `the assistant returned HTTP ${res.status}`);
  const up = Upstream.safeParse(await res.json().catch(() => null));
  if (!up.success) return jsonError(502, "unexpected reply from the assistant");
  return Response.json({
    answer: up.data.choices[0]!.message.content,
    trace_id: up.data.x_trace_id ?? res.headers.get("x-trace-id"),
    session_id: up.data.x_session_id ?? res.headers.get("x-session-id"),
  });
}
