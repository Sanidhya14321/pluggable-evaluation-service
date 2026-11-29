import { test, expect } from "@playwright/test";
import { encode } from "next-auth/jwt";

test("reviewer sign-in protects reports and playground", async ({ request }) => {
  const report = await request.get("/ui/runs", { maxRedirects: 0 });
  expect(report.status()).toBe(302);
  expect(report.headers().location).toContain("/api/auth/signin");
  const playground = await request.get("/playground", { maxRedirects: 0 });
  expect(playground.headers().location).toContain("/api/auth/signin");
});

test("reviewer can drill from a stored run to its case", async ({ page, request, context }) => {
  const api = process.env.EVAL_TEST_API || "http://localhost:8000";
  const target = process.env.EVAL_TEST_ECHO || "http://echo-target:8000";
  const res = await request.post(`${api}/runs`, {
    data: { plugin: "echo", set: "echo", target },
  });
  expect(res.status()).toBe(201);
  const { run } = await res.json();
  await context.addCookies([{
    name: "next-auth.session-token",
    value: await encode({ secret: "ci-only-session-secret-for-playwright", token: { sub: "ci-reviewer" } }),
    url: "http://localhost:3000",
  }]);
  await page.goto(`/ui/runs/${run.id}`);
  await page.locator(`a[href^="/ui/runs/${run.id}/checks/"]`).first().click();
  await expect(page).toHaveURL(/\/checks\//);
  await page.locator(`a[href^="/ui/runs/${run.id}/cases/"]`).first().click();
  await expect(page).toHaveURL(/\/cases\//);
});
