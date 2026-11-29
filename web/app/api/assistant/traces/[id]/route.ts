import { TRACE_ID, assistantUrl, gate, jsonError, serviceHeaders } from "@/lib/assistant";

export async function GET(_req: Request, { params }: { params: Promise<{ id: string }> }): Promise<Response> {
  const g = await gate("trace");
  if ("denied" in g) return g.denied;
  const { id } = await params;
  if (!TRACE_ID.test(id)) return jsonError(400, "invalid trace id");
  let res: Response;
  try {
    res = await fetch(`${assistantUrl()}/traces/${id}`, {
      headers: serviceHeaders(),
      signal: AbortSignal.timeout(15_000),
      redirect: "error",
      cache: "no-store",
    });
  } catch {
    return jsonError(502, "the assistant is unreachable");
  }
  if (res.status === 404) return jsonError(404, "no such trace");
  if (!res.ok) return jsonError(502, `the assistant returned HTTP ${res.status}`);
  return Response.json(await res.json());
}
