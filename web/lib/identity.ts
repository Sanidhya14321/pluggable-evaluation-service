/**
 * Who is calling, as evalcore sees it (server-only).
 *
 * The signed-in GitHub login (Auth.js session cookie) is exchanged for a 15-minute evalcore
 * token with the backend-for-frontend secret; tokens are cached in this server process until a
 * minute before they expire, then minted again. Roles always come from evalcore.
 */
import "server-only";

import { headers } from "next/headers";
import { z } from "zod";

import { auth } from "@/auth";

const Token = z.object({ access_token: z.string(), expires_in: z.number(), roles: z.array(z.string()) });

export type Viewer = { login: string; roles: string[]; token: string };

const cache = new Map<string, { token: string; roles: string[]; until: number }>();

function evalcoreUrl(): string {
  return (process.env.EVALCORE_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
}

/** The end user's IP as Vercel reports it (it overwrites X-Forwarded-For with the client). */
export async function clientIp(): Promise<string> {
  const h = await headers();
  return (h.get("x-real-ip") ?? h.get("x-forwarded-for")?.split(",")[0] ?? "unknown").trim().slice(0, 64);
}

/** Headers on every server → evalcore call: who the BFF is, and whose IP to rate-limit. */
export async function bffHeaders(): Promise<Record<string, string>> {
  const out: Record<string, string> = { "X-Client-IP": await clientIp() };
  if (process.env.EVAL_BFF_SECRET) out["X-BFF-Secret"] = process.env.EVAL_BFF_SECRET;
  return out;
}

async function mint(login: string): Promise<{ token: string; roles: string[]; until: number }> {
  const secret = process.env.EVAL_BFF_SECRET;
  if (!secret) throw new Error("sign-in is not configured on the server (EVAL_BFF_SECRET)");
  const res = await fetch(`${evalcoreUrl()}/auth/token`, {
    method: "POST",
    headers: { "content-type": "application/json", ...(await bffHeaders()) },
    body: JSON.stringify({ github_login: login }),
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(10_000),
  });
  if (!res.ok) throw new Error(`evalcore refused the sign-in (HTTP ${res.status})`);
  const t = Token.parse(await res.json());
  return { token: t.access_token, roles: t.roles, until: Date.now() + (t.expires_in - 60) * 1000 };
}

/** The signed-in viewer with a valid evalcore token, or null when signed out. */
export async function getViewer(): Promise<Viewer | null> {
  const session = await auth();
  const login = session?.login;
  if (!login) return null;
  let entry = cache.get(login);
  if (!entry || entry.until <= Date.now()) {
    entry = await mint(login);
    cache.set(login, entry);
  }
  return { login, roles: entry.roles, token: entry.token };
}

/** Like getViewer, but a sign-in misconfiguration reads as "signed out" (pages still render). */
export async function getViewerSafe(): Promise<{ viewer: Viewer | null; error: string | null }> {
  try {
    return { viewer: await getViewer(), error: null };
  } catch (e) {
    return { viewer: null, error: (e as Error).message };
  }
}

export function can(viewer: Viewer | null, role: "reviewer" | "runner" | "admin"): boolean {
  return !!viewer && (viewer.roles.includes(role) || viewer.roles.includes("admin"));
}

export async function authHeaders(viewer: Viewer | null): Promise<Record<string, string>> {
  return { ...(await bffHeaders()), ...(viewer ? { Authorization: `Bearer ${viewer.token}` } : {}) };
}
