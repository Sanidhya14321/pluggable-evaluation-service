import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

const QUEUE = "/testsets/echo/review";

test("a viewer cannot see the publish action, and gets 403 if forced", async ({ page }) => {
  await signIn(page, "victor"); // not in EVAL_REVIEWERS: a viewer
  await page.goto(QUEUE);
  await expect(page.getByText(/viewing this queue read-only as victor/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Publish/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Approve/ })).toHaveCount(0);

  const forced = await page.request.post("/api/review", {
    data: { action: "publish", name: "echo" },
    headers: { Origin: new URL(page.url()).origin },
  });
  expect(forced.status()).toBe(403);
  expect((await forced.json()).error).toMatch(/403/);

  const approve = await page.request.post("/api/review", {
    data: { action: "approve", name: "echo", case_ids: ["e2e-unreviewed"] },
    headers: { Origin: new URL(page.url()).origin },
  });
  expect(approve.status()).toBe(403);
});

test("signed out: no actions, and the API refuses writes", async ({ page }) => {
  await page.goto(QUEUE);
  await expect(page.getByRole("button", { name: /Publish/ })).toHaveCount(0);
  const r = await page.request.post("/api/review", {
    data: { action: "publish", name: "echo" },
    headers: { Origin: new URL(page.url()).origin },
  });
  expect(r.status()).toBe(401);
});

test("cross-origin writes are refused before reaching evalcore", async ({ page }) => {
  await signIn(page, "rita");
  const r = await page.request.post("/api/review", {
    data: { action: "publish", name: "echo" },
    headers: { Origin: "https://evil.example" },
  });
  expect(r.status()).toBe(403);
  expect((await r.json()).error).toMatch(/cross-origin/);
});

test("the review queue blocks publishing until every case is reviewed", async ({ page }) => {
  await signIn(page, "rita"); // EVAL_REVIEWERS=rita
  await page.goto(QUEUE);
  const publish = page.getByRole("button", { name: /Publish as a new version/ });
  await expect(publish).toBeDisabled();
  await expect(page.getByText(/Publishing is disabled: .*unreviewed case\(s\): \['e2e-unreviewed'\]/)).toBeVisible();

  await page.goto(`${QUEUE}?case=e2e-unreviewed`);
  await expect(page.getByText("LLM-drafted")).toBeVisible();
  await page.waitForLoadState("networkidle"); // hydrated: the shortcut handler is attached (CI is slower)
  await page.keyboard.press("a"); // approve via the keyboard shortcut
  await expect(page.getByRole("status").filter({ hasText: "Approved e2e-unreviewed" })).toBeVisible();
  await page.reload();
  await expect(page.getByText(/Reviewed by github:rita/).first()).toBeVisible();

  await expect(publish).toBeEnabled();
  await publish.click();
  await expect(page).toHaveURL(/\/testsets\?published=echo/);
  await expect(page.getByRole("status").filter({ hasText: "Published echo@v2" })).toBeVisible();
  await expect(page.locator("tr", { hasText: "v2" }).first()).toBeVisible();
});
