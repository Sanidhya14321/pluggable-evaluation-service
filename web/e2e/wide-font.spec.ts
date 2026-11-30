import { expect, test } from "@playwright/test";

/**
 * CI renders with Linux fallback fonts, which are wider than macOS's: the header once fit
 * 375px locally and overflowed by 6px in CI. Force a wide font (Verdana) so the same failure
 * shows up on any machine. Set via the DOM, not a <style> tag: the CSP blocks inline styles.
 */
for (const path of ["/", "/dashboard", "/conformance", "/history", "/quality", "/about/stack", "/playground"]) {
  test(`375px with a wide font: ${path} has no horizontal scroll`, async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 800 });
    await page.goto(path);
    await page.evaluate(() => {
      for (const el of Array.from(document.querySelectorAll<HTMLElement>("body *"))) el.style.fontFamily = "Verdana, sans-serif";
    });
    const { scroll, width } = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      width: document.documentElement.clientWidth,
    }));
    expect(scroll).toBeLessThanOrEqual(width);
  });
}
