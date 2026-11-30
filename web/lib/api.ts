/**
 * Server-side evalcore client. Paths and parameters are typed from the OpenAPI schema
 * (lib/openapi.d.ts); every response body is validated with zod (lib/schemas.ts). Runs only on
 * the server: EVALCORE_URL is never sent to the browser.
 */
import "server-only";

import createClient from "openapi-fetch";
import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { z } from "zod";

import { authHeaders, getViewerSafe } from "./identity";
import type { paths } from "./openapi";
import * as S from "./schemas";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function baseUrl(): string {
  return (process.env.EVALCORE_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
}

const client = createClient<paths>({ baseUrl: baseUrl(), cache: "no-store", redirect: "error" });

// Every call carries the BFF identity, the end user's IP (for evalcore's rate limits) and,
// when someone is signed in, their short-lived evalcore token. Roles are enforced by evalcore.
client.use({
  async onRequest({ request }) {
    const { viewer } = await getViewerSafe();
    for (const [k, v] of Object.entries(await authHeaders(viewer))) request.headers.set(k, v);
    return request;
  },
});

/** Parse a body with its schema; a mismatch is an error, never a silently wrong page. */
export function parse<T extends z.ZodType>(schema: T, body: unknown, what: string): z.infer<T> {
  const out = schema.safeParse(body);
  if (!out.success) {
    throw new ApiError(`${what}: unexpected response shape (${z.prettifyError(out.error)})`, 502);
  }
  return out.data;
}

type Result = { data?: unknown; error?: unknown; response: Response };

async function call<T extends z.ZodType>(p: Promise<Result>, schema: T, what: string, missing?: z.input<T>) {
  let res: Result;
  try {
    res = await p;
  } catch (e) {
    throw new ApiError(`${what}: evalcore unreachable (${(e as Error).message})`, 503);
  }
  if (res.response.status === 401) {
    const path = (await headers()).get("x-eval-return-path") || "/";
    const callback = path.startsWith("/") && !path.startsWith("//") ? path : "/";
    redirect(`/signin?callbackUrl=${encodeURIComponent(callback)}`);
  }
  if (res.response.status === 404) {
    if (missing !== undefined) return parse(schema, missing, what);
    notFound();
  }
  if (!res.response.ok) {
    const detail = (res.error as { detail?: unknown } | undefined)?.detail;
    throw new ApiError(`${what}: ${typeof detail === "string" ? detail : res.response.statusText}`, res.response.status);
  }
  return parse(schema, res.data, what);
}

export const api = {
  releases: () => call(client.GET("/releases"), z.array(S.Release), "releases"),
  release: (id: string) =>
    call(client.GET("/releases/{release_id}", { params: { path: { release_id: id } } }), S.Release, `release ${id}`),
  runs: () => call(client.GET("/runs"), z.array(S.Run), "runs"),
  report: (id: string) =>
    call(client.GET("/runs/{run_id}", { params: { path: { run_id: id } } }), S.Report, `run ${id}`),
  check: (id: string, name: string) =>
    call(
      client.GET("/runs/{run_id}/checks/{name}", { params: { path: { run_id: id, name } } }),
      S.CheckView,
      `check ${name}`,
    ),
  case: (id: string, caseId: string) =>
    call(
      client.GET("/runs/{run_id}/cases/{case_id}", { params: { path: { run_id: id, case_id: caseId } } }),
      S.CaseDetail,
      `case ${caseId}`,
    ),
  catalog: () => call(client.GET("/testsets/catalog"), z.array(S.CatalogEntry), "test sets"),
  draft: (name: string) =>
    call(client.GET("/testsets/{name}/draft", { params: { path: { name } } }), S.Draft, `draft ${name}`),
  conformance: () => call(client.GET("/conformance/latest"), S.ConfLatest, "conformance report", { report: null }),
  conformanceHistory: () => call(client.GET("/conformance/history"), S.ConfHistory, "conformance history"),
  releaseHistory: () => call(client.GET("/history/releases"), S.ReleaseHistory, "release history"),
  qualitySummary: () => call(client.GET("/quality/summary"), S.QualitySummary, "test-suite history"),
  qualityFlaky: () => call(client.GET("/quality/flaky"), S.QualityFlaky, "flaky tests"),
  evaluatorAccuracy: () => call(client.GET("/meta/evaluator"), S.MetaLatest, "evaluator accuracy", { report: null }),
  conformanceRule: (id: string) =>
    call(
      client.GET("/conformance/rules/{rule_id}", { params: { path: { rule_id: id } } }),
      S.ConfRuleDetail,
      `conformance rule ${id}`,
    ),
};
