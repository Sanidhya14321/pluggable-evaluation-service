import { expect, test } from "@playwright/test";

import { openRelease } from "./helpers";

test("release → failing check → failing case in exactly two clicks", async ({ page }) => {
  await openRelease(page);
  await expect(page.getByText("Release not certified")).toBeVisible();

  // CLICK 1: a failing check of the not-certified component, straight from the release page.
  await page.getByRole("link", { name: /status_ok/ }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "status_ok" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Failing cases \(\d+\)/ })).toBeVisible();

  // CLICK 2: the first failing case, with its plain-language reason and raw evidence.
  const failing = page.locator("section[aria-labelledby=failing] li").first();
  const reason = (await failing.locator("p").first().innerText()).trim();
  await failing.getByRole("link").first().click();
  await expect(page.getByRole("heading", { name: "Verdicts, failures first" })).toBeVisible();
  await expect(page.getByText(reason).first()).toBeVisible();
  await expect(page.getByText("Raw observation (JSON)")).toBeVisible();
});

test("a case with no expected status renders N/A", async ({ page }) => {
  await openRelease(page);
  await page.getByRole("link", { name: /status_ok/ }).first().click();
  const runPath = await page.getByRole("link", { name: /← Run/ }).getAttribute("href");
  expect(runPath).toMatch(/^\/runs\/[a-f0-9]+$/);
  await page.goto(`${runPath}/cases/ok-body-only`);
  await expect(page.getByRole("heading", { level: 1, name: "ok-body-only" })).toBeVisible();
  const verdict = page.getByRole("listitem").filter({ has: page.getByRole("link", { name: "status_ok", exact: true }) });
  await expect(verdict.locator("[data-status=na]")).toHaveText("N/A");
  await expect(verdict.getByText("0", { exact: true })).toHaveCount(0);
});
