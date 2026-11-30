import { expect, test, type Page } from "@playwright/test";

import { expectAccessible, openRelease } from "./helpers";

async function pages(page: Page): Promise<string[]> {
  await openRelease(page);
  const release = new URL(page.url()).pathname;
  await page.getByRole("link", { name: /status_ok/ }).first().click();
  await page.waitForURL(/\/runs\/[^/]+\/checks\//);
  const check = new URL(page.url()).pathname;
  const run = check.replace(/\/checks\/.*/, "");
  const caseHref = await page.locator("section[aria-labelledby=failing] li a").first().getAttribute("href");
  const chart = `${run}/checks/latency_p95_ms`; // Recharts under the CSP
  return ["/", "/releases", release, "/runs", run, check, chart, caseHref!, "/testsets", "/testsets/echo/review", "/playground", "/conformance", "/conformance/R46", "/history", "/quality", "/dashboard", "/about", "/about/architecture", "/about/options", "/about/stack", "/about/decisions", "/about/conformance"];
}

test("every page: no serious or critical axe violations, in light and dark", async ({ page }) => {
  test.setTimeout(180_000); // 24 pages × 2 colour schemes
  for (const path of await pages(page)) {
    for (const scheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: scheme });
      await page.goto(path);
      await expect(page.locator("main")).toBeVisible();
      await page.waitForLoadState("networkidle"); // code-split charts finish rendering first
      await test.step(`${path} (${scheme})`, () => expectAccessible(page));
    }
  }
});

test("CSP: a nonce policy is sent and nothing is blocked", async ({ page }) => {
  const violations: string[] = [];
  page.on("console", (m) => {
    if (/Content Security Policy|Refused to/.test(m.text())) violations.push(m.text());
  });
  for (const path of await pages(page)) {
    const res = await page.goto(path);
    const csp = res!.headers()["content-security-policy"] ?? "";
    expect(csp).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+' 'strict-dynamic'/);
    expect(csp).toContain("frame-ancestors 'none'");
    expect(res!.headers()["x-content-type-options"]).toBe("nosniff");
    await page.waitForLoadState("networkidle");
  }
  expect(violations).toEqual([]);
});

test("keyboard: skip link and visible focus", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();
});
