import "server-only";

/**
 * Start an evaluation run for the /evaluate page, called by the /api/runs route (same-origin
 * checked there). Access control is evalcore's: the call carries the signed-in user's token and
 * evalcore answers 401/403 (runner role) and 400 (target outside the allow-list) itself.
 * Runs are synchronous in evalcore, so the timeout is long; the result links to the report.
 */
import { revalidatePath } from "next/cache";
import { z } from "zod";

import { authHeaders, getViewer } from "./identity";

export const RunInput = z
  .object({
    plugin: z.string().min(1).max(200),
    set: z.string().min(1).max(200),
    target: z.string().url().max(2000),
    target_version: z.string().trim().min(1).max(200),
    seed: z.number().int().min(0).max(2 ** 32 - 1).optional(),
  })
  .strict();
export type RunInput = z.infer<typeof RunInput>;

const Created = z.object({
  run: z.object({ id: z.string() }),
  certified: z.boolean(),
  decision_reason: z.string(),
});

export type RunResult =
  | { ok: true; run_id: string; certified: boolean; decision_reason: string; status: 201 }
  | { ok: false; error: string; status: number };

const RUN_TIMEOUT_MS = 280_000; // under the route's 300 s maxDuration, so we answer before Vercel cuts us off

function base(): string {
  return (process.env.EVALCORE_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
}

export async function startRun(input: RunInput): Promise<RunResult> {
  let viewer;
  try {
    viewer = await getViewer();
  } catch (e) {
    return { ok: false, error: (e as Error).message, status: 503 };
  }
  if (!viewer) return { ok: false, error: "Sign in first: runs are started under your name.", status: 401 };
  const res = await fetch(`${base()}/runs`, {
    method: "POST",
    headers: { "content-type": "application/json", ...(await authHeaders(viewer)) },
    body: JSON.stringify(input),
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(RUN_TIMEOUT_MS),
  }).catch((e: Error) => (e.name === "TimeoutError" ? "timeout" : null));
  if (res === "timeout") return { ok: false, error: "Still running after almost 5 minutes. evalcore keeps going and stores the result: check Runs in a few minutes.", status: 504 };
  if (!res) return { ok: false, error: "evalcore is unreachable", status: 502 };
  const payload = (await res.json().catch(() => ({}))) as { detail?: unknown };
  if (!res.ok) {
    const detail = typeof payload.detail === "string" ? payload.detail : "";
    const prefix =
      res.status === 403
        ? "Your account does not have the runner role (403)"
        : res.status === 401
          ? "Not signed in (401)"
          : res.status === 429
            ? "Too many runs right now (429)"
            : `Refused (${res.status})`;
    return { ok: false, error: detail ? `${prefix}: ${detail}` : prefix, status: res.status };
  }
  const out = Created.safeParse(payload);
  if (!out.success) return { ok: false, error: "evalcore returned an unexpected run report", status: 502 };
  revalidatePath("/runs");
  return {
    ok: true,
    run_id: out.data.run.id,
    certified: out.data.certified,
    decision_reason: out.data.decision_reason,
    status: 201,
  };
}
