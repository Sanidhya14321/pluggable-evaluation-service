import { z } from "zod";

import { ChatBody, assistantUrl, gate, jsonError, serviceHeaders } from "@/lib/assistant";

// Signed-in users only, rate-limited per user and per IP (lib/assistant.ts gate); the assistant
// itself requires the internal service key, which only this server holds.
const Upstream = z.object({
  choices: z.array(z.object({ message: z.object({ content: z.string() }) })).min(1),
  x_trace_id: z.string().nullable().optional(),
  x_session_id: z.string().nullable().optional(),
});

export async function POST(req: Request): Promise<Response> {
  const g = await gate("chat");
  if ("denied" in g) return g.denied;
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
  const headers: Record<string, string> = { "content-type": "application/json", ...serviceHeaders() };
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
  if (res.status === 429) return jsonError(429, "the assistant is busy or its daily budget is spent", { "Retry-After": res.headers.get("retry-after") ?? "60" });
  if (!res.ok) return jsonError(res.status === 400 || res.status === 422 ? 400 : 502, `the assistant returned HTTP ${res.status}`);
  const up = Upstream.safeParse(await res.json().catch(() => null));
  if (!up.success) return jsonError(502, "unexpected reply from the assistant");
  return Response.json({
    answer: up.data.choices[0]!.message.content,
    trace_id: up.data.x_trace_id ?? res.headers.get("x-trace-id"),
    session_id: up.data.x_session_id ?? res.headers.get("x-session-id"),
  });
}
