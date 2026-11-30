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
