/** Server-side proxy helpers for the assistant (backend-for-frontend). */
import "server-only";

import { z } from "zod";

import { clientIp, getViewer, type Viewer } from "./identity";
import { allow } from "./rate-limit";

export const MAX_MESSAGES = 30;
export const MAX_CHARS = 4000;
export const PER_USER_PER_MIN = Number(process.env.PLAYGROUND_PER_MIN ?? 10);
export const PER_IP_PER_MIN = Number(process.env.PLAYGROUND_IP_PER_MIN ?? 20);

/** What the browser may send: bounded, user/assistant turns only (no system prompt from clients). */
export const ChatBody = z
  .object({
    messages: z
      .array(z.object({ role: z.enum(["user", "assistant"]), content: z.string().min(1).max(MAX_CHARS) }).strict())
      .min(1)
      .max(MAX_MESSAGES),
    session_id: z.string().regex(/^[A-Za-z0-9_-]{1,80}$/).nullable().optional(),
  })
  .strict();

export function assistantUrl(): string {
  return (process.env.ASSISTANT_URL ?? "http://127.0.0.1:8004").replace(/\/$/, "");
}

/** The internal key the assistant requires (common/security.py), when configured. */
export function serviceHeaders(): Record<string, string> {
  return process.env.SERVICE_KEY ? { "X-Service-Key": process.env.SERVICE_KEY } : {};
}

export const TRACE_ID = /^[A-Za-z0-9_-]{1,80}$/;

export function jsonError(status: number, message: string, extra: Record<string, string> = {}): Response {
  return Response.json({ error: message }, { status, headers: extra });
}

/** Signed in, and within the per-user and per-IP limits; else the Response to return. */
export async function gate(kind: "chat" | "trace"): Promise<{ viewer: Viewer } | { denied: Response }> {
  let viewer: Viewer | null;
  try {
    viewer = await getViewer();
  } catch {
    return { denied: jsonError(503, "sign-in is not available right now") };
  }
  if (!viewer) return { denied: jsonError(401, "sign in to use the playground") };
  const scale = kind === "trace" ? 5 : 1; // reading traces is cheap; chatting calls the LLM
  for (const [key, limit] of [
    [`u:${viewer.login}:${kind}`, PER_USER_PER_MIN * scale],
    [`ip:${await clientIp()}:${kind}`, PER_IP_PER_MIN * scale],
  ] as const) {
    const r = allow(key, limit);
    if (!r.ok) return { denied: jsonError(429, "too many requests: slow down", { "Retry-After": String(r.retryAfter) }) };
  }
  return { viewer };
}
