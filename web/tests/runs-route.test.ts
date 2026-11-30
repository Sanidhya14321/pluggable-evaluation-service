// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";

const startRun = vi.fn();
vi.mock("next/cache", () => ({ revalidatePath: vi.fn() }));
vi.mock("@/lib/identity", () => ({ getViewer: vi.fn(), authHeaders: vi.fn() }));
vi.mock("@/lib/run-actions", async (orig) => ({
  ...(await orig<typeof import("@/lib/run-actions")>()),
  startRun: (...a: unknown[]) => startRun(...a),
}));

const { POST } = await import("@/app/api/runs/route");

const good = { plugin: "chat", set: "chat/banking@1", target: "https://chat.example.com/v1?model=m", target_version: "m@1", seed: 42 };

function req(body: unknown, origin: string | null = "https://app.example.com") {
  const headers: Record<string, string> = { host: "app.example.com", "content-type": "application/json" };
  if (origin) headers.origin = origin;
  return new Request("https://app.example.com/api/runs", { method: "POST", headers, body: typeof body === "string" ? body : JSON.stringify(body) });
}

describe("POST /api/runs", () => {
  beforeEach(() => startRun.mockReset());

  it("refuses a cross-origin request before doing anything", async () => {
    const res = await POST(req(good, "https://evil.example.org"));
    expect(res.status).toBe(403);
    expect(startRun).not.toHaveBeenCalled();
  });

  it("refuses a body that is not JSON or misses the target version", async () => {
    expect((await POST(req("{not json"))).status).toBe(400);
    const noVersion: Partial<typeof good> = { ...good };
    delete noVersion.target_version;
    expect((await POST(req(noVersion))).status).toBe(400);
    expect((await POST(req({ ...good, target_version: "   " }))).status).toBe(400);
    expect((await POST(req({ ...good, admin: true }))).status).toBe(400); // strict: no extra fields
    expect(startRun).not.toHaveBeenCalled();
  });

  it("forwards a valid request and passes evalcore's status through", async () => {
    startRun.mockResolvedValue({ ok: false, error: "Your account does not have the runner role (403)", status: 403 });
    const res = await POST(req(good));
    expect(startRun).toHaveBeenCalledWith(good);
    expect(res.status).toBe(403);
    expect(await res.json()).toMatchObject({ ok: false });
  });
});
