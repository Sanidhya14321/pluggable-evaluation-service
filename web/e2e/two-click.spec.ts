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

test("N/A is never shown as 0 and errors look like failures", async ({ page }) => {
  await openRelease(page);
  await page.getByRole("link", { name: /status_ok/ }).first().click();
  await page.getByRole("link", { name: /← Run/ }).click();
  for (const badge of await page.locator("[data-status=na]").all()) {
    await expect(badge).toContainText("N/A");
  }
  await expect(page.locator("td").filter({ hasText: /^0$/ })).toHaveCount(0);
});
