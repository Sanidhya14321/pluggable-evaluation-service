import { expect, test } from "@playwright/test";

// The seed stores a real conformance check of five rules (scripts/e2e/seed.py).
test("conformance: score, a failing rule's reason, and its raw evidence one click away", async ({ page }) => {
  await page.goto("/conformance");
  await expect(page.getByRole("heading", { name: "Conformance", level: 1 })).toBeVisible();
  await expect(page.getByText(/rules pass/)).toBeVisible();
  // a manual rule without a confirmation is pending, and is labelled as not a pass
  const r00 = page.getByRole("row").filter({ has: page.getByRole("link", { name: "R00" }) });
  await expect(r00.getByText("Manual pending (not a pass)")).toBeVisible();
  await page.getByRole("link", { name: "R46" }).click();
  await expect(page).toHaveURL(/\/conformance\/R46$/);
  await page.getByText("Raw evidence").first().click();
  await expect(page.locator("pre").first()).toContainText("REFLECTION.md");
  await expect(page.getByRole("heading", { name: "Over time" })).toBeVisible();
});
