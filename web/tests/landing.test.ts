/**
 * The landing page must stay public when the API needs sign-in (EVAL_PUBLIC_READ=0): the API
 * client's redirect to sign-in becomes a "sign in to see live status" prompt, not a redirect of
 * the whole page. Any other redirect or not-found still propagates.
 */
import { vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("@/lib/api", () => ({ api: {} }));

import { SignInRequired, safe } from "@/components/landing";

function redirectError(to: string): Error {
  return Object.assign(new Error("NEXT_REDIRECT"), { digest: `NEXT_REDIRECT;replace;${to};307;` });
}

describe("landing widgets when reading needs sign-in", () => {
  it.each(["/signin?callbackUrl=%2F", "/api/auth/signin?callbackUrl=%2F"])("%s → SignInRequired", async (to) => {
    const out = await safe(Promise.reject(redirectError(to)));
    expect(out).toBeInstanceOf(SignInRequired);
  });

  it("another redirect still propagates", async () => {
    await expect(safe(Promise.reject(redirectError("/elsewhere")))).rejects.toThrow("NEXT_REDIRECT");
  });

  it("an API failure becomes a visible error, not a sample", async () => {
    const out = await safe(Promise.reject(new Error("evalcore unreachable")));
    expect(out).toBeInstanceOf(Error);
    expect((out as Error).message).toBe("evalcore unreachable");
  });
});
