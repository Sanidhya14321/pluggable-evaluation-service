import { expect, test } from "@playwright/test";

// Runs in the "mobile" project (375px): no page may scroll sideways.
for (const path of ["/", "/dashboard", "/releases", "/runs", "/testsets", "/testsets/echo/review", "/playground", "/conformance", "/history", "/quality", "/about", "/about/architecture", "/about/options", "/about/stack", "/about/decisions", "/about/conformance"]) {
  test(`375px: ${path} has no horizontal scroll`, async ({ page }) => {
    await page.goto(path);
    const { scroll, width } = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      width: document.documentElement.clientWidth,
    }));
    expect(scroll).toBeLessThanOrEqual(width);
  });
}

test("mobile navigation can reach secondary pages and dismisses on Escape", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Main" });
  const menu = nav.getByText("Menu", { exact: true });
  const quality = nav.getByRole("link", { name: "Quality" });

  await expect(quality).toBeHidden();
  await menu.click();
  await expect(quality).toBeVisible();
  await quality.focus();
  await page.keyboard.press("Escape");
  await expect(quality).toBeHidden();

  await menu.click();
  await quality.click();
  await expect(page).toHaveURL(/\/quality$/);
  await expect(quality).toBeHidden();
});

test("mobile test-set versions keep the published date within the viewport", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/testsets");
  const versionTable = page.getByRole("table", { name: "Version history of echo", exact: true });
  const date = versionTable.locator('[data-label="Published"]').first();
  await expect(date).toBeVisible();
  const bounds = await date.boundingBox();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(320);
  expect(await versionTable.evaluate((table) => table.scrollWidth)).toBeLessThanOrEqual(await versionTable.evaluate((table) => table.clientWidth));
});

test("narrow architecture text and tablet check tables fit the page", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto("/about/architecture");
  await expect(page.getByRole("heading", { name: "Architecture", exact: true })).toBeVisible();
  expect(await page.locator("html").evaluate((html) => html.scrollWidth)).toBe(320);

  await page.setViewportSize({ width: 768, height: 850 });
  await page.goto("/");
  await page.getByRole("link", { name: "See a failing case in two clicks" }).click();
  const checks = page.getByRole("table", { name: /Checks in this run/ });
  await expect(checks).toBeVisible();
  expect(await page.locator("html").evaluate((html) => html.scrollWidth)).toBe(768);
  expect(await checks.evaluate((table) => table.getBoundingClientRect().width)).toBeLessThan(768);
});
