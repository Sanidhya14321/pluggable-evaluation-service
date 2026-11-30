import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

/** Sign in with the tests-only provider (E2E_DEV_LOGIN=1). evalcore assigns the roles. */
export async function signIn(page: Page, login: string): Promise<void> {
  await page.goto("/");
  await page.getByLabel("Dev login").fill(login);
  await page.getByRole("button", { name: "Dev sign-in" }).click();
  await expect(page.getByText(login, { exact: true })).toBeVisible();
}

/** The latest release's page (seeded: e2e-echo, not certified). */
export async function openRelease(page: Page): Promise<void> {
  await page.goto("/dashboard");
  await page.getByRole("link", { name: /open release/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "e2e-echo" })).toBeVisible();
}

/** No serious or critical WCAG 2.x A/AA violations on the current page. */
export async function expectAccessible(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  const bad = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([]);
}
