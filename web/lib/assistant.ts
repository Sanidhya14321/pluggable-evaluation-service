/** Server-side proxy helpers for the assistant (backend-for-frontend). */
import "server-only";

import { z } from "zod";

export const MAX_MESSAGES = 30;
export const MAX_CHARS = 4000;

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

export const TRACE_ID = /^[A-Za-z0-9_-]{1,80}$/;

export function jsonError(status: number, message: string): Response {
  return Response.json({ error: message }, { status });
}
