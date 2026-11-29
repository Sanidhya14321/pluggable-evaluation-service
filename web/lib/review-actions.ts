import "server-only";

/**
 * Reviewer actions, called by the /api/review route (same-origin checked there).
 * The UI may hide a button; access control is evalcore's: every call carries the signed-in
 * user's token and evalcore answers 401/403 itself. reviewed_by is never sent: evalcore takes
 * it from the token.
 */
import { revalidatePath } from "next/cache";
import { z } from "zod";

import { authHeaders, getViewer } from "./identity";

export type ActionResult = { ok: true; message: string; status: number } | { ok: false; error: string; status: number };

const Name = z.string().min(1).max(200);
const Ids = z.array(z.string().min(1).max(200)).min(1).max(500);
const JsonObject = z.record(z.string(), z.unknown());

function base(): string {
  return (process.env.EVALCORE_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
}

async function post(path: string, body: unknown, done: string, name: string): Promise<ActionResult> {
  let viewer;
  try {
    viewer = await getViewer();
  } catch (e) {
    return { ok: false, error: (e as Error).message, status: 503 };
  }
  if (!viewer) return { ok: false, error: "Sign in as a reviewer first.", status: 401 };
  const res = await fetch(`${base()}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", ...(await authHeaders(viewer)) },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(30_000),
  }).catch(() => null);
  if (!res) return { ok: false, error: "evalcore is unreachable", status: 502 };
  const payload = (await res.json().catch(() => ({}))) as { detail?: unknown; error?: unknown };
  if (!res.ok) {
    const why = typeof payload.detail === "string" ? payload.detail : typeof payload.error === "string" ? payload.error : "";
    const prefix = res.status === 403 ? "Not allowed (403)" : res.status === 401 ? "Not signed in (401)" : `Refused (${res.status})`;
    return { ok: false, error: why ? `${prefix}: ${why}` : prefix, status: res.status };
  }
  revalidatePath(`/testsets/${encodeURIComponent(name)}/review`);
  revalidatePath("/testsets");
  return { ok: true, message: done, status: 200 };
}

const seg = (name: string) => name.split("/").map(encodeURIComponent).join("/");

export async function reviewCases(name: string, caseIds: string[], decision: "approve" | "reject"): Promise<ActionResult> {
  const n = Name.parse(name);
  const ids = Ids.parse(caseIds);
  const d = z.enum(["approve", "reject"]).parse(decision);
  return post(`/testsets/${seg(n)}/review`, { case_ids: ids, decision: d }, d === "approve" ? `Approved ${ids.join(", ")}` : `Rejected ${ids.join(", ")}`, n);
}

export async function editCase(name: string, caseId: string, input: unknown, expected: unknown): Promise<ActionResult> {
  const n = Name.parse(name);
  const id = Name.parse(caseId);
  const body = { input: JsonObject.parse(input), expected: JsonObject.parse(expected) };
  return post(`/testsets/${seg(n)}/cases/${encodeURIComponent(id)}`, body, `Saved ${id}: it needs review again`, n);
}

export async function publishSet(name: string): Promise<ActionResult> {
  const n = Name.parse(name);
  return post(`/testsets/${seg(n)}/publish`, undefined, "Published a new version", n);
}
