import { createHmac } from "node:crypto";
import { session, upstream } from "../../../lib/auth.js";

export const maxDuration = 150;

export async function POST(request) {
  if (request.headers.get("origin") !== new URL(request.url).origin) {
    return Response.json({ error: "Invalid request origin" }, { status: 403 });
  }
  const user = (await session())?.user;
  if (!user?.id) {
    return Response.json({ error: "Sign in to use the playground" }, { status: 401 });
  }
  try {
    const { conversation, messages } = await request.json();
    if (
      typeof conversation !== "string" || !/^[a-f0-9-]{36}$/.test(conversation) ||
      !Array.isArray(messages) || !messages.length || messages.length > 25 ||
      messages.at(-1)?.role !== "user" ||
      !messages.every((message) =>
        ["user", "assistant"].includes(message?.role) &&
        typeof message.content === "string" &&
        message.content.trim().length > 0 && message.content.length <= 3000)
    ) {
      return Response.json({ error: "Invalid conversation" }, { status: 400 });
    }
    const key = process.env.INTERNAL_SERVICE_KEY;
    if (!key || !process.env.NEXTAUTH_SECRET) throw new Error("Missing service configuration");
    const id = createHmac("sha256", process.env.NEXTAUTH_SECRET)
      .update(JSON.stringify([user.id, conversation])).digest("hex");
    const assistant = upstream("ASSISTANT_ORIGIN");
    const res = await fetch(new URL("/v1/chat/completions", assistant), {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Service-Key": key,
        "X-Session-Id": id,
      },
      body: JSON.stringify({ model: "northwind-assistant", messages, stream: false }),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(140000),
    });
    if (res.status === 429) {
      return Response.json({ error: "Too many requests. Try again shortly." }, { status: 429 });
    }
    if (!res.ok) throw new Error("Assistant request failed");
    const completion = await res.json();
    return Response.json({
      answer: completion.choices[0].message.content,
      trace: completion.x_trace_id,
    }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    return Response.json({ error: error instanceof SyntaxError
      ? "Invalid JSON"
      : "The assistant is unavailable" }, { status: error instanceof SyntaxError ? 400 : 502 });
  }
}
