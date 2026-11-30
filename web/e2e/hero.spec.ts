import { expect, test } from "@playwright/test";

const API = "http://127.0.0.1:8790"; // the seeded evalcore of playwright.config.ts (public read)

test("hero: live numbers are the API's numbers", async ({ page, request }) => {
  const releases = await (await request.get(`${API}/releases`)).json();
  const conf = (await (await request.get(`${API}/conformance/latest`)).json()).report;
  const latest = releases[0];
  const required = latest.components.filter((c: { required: boolean }) => c.required);
  const done = required.filter((c: { certified: boolean }) => c.certified).length;

  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("good enough to ship");
  const strip = page.getByLabel("Live status figures");
  await expect(strip).toContainText(`${done} / ${required.length}`);
  await expect(strip).toContainText(`${conf.summary.PASS} / ${conf.summary.total} rules pass`);
  await expect(strip.getByText(latest.certified ? "Certified" : "Not certified")).toBeVisible();
});

test("hero: 'See a failing case' reaches a failing case in two more clicks", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "See a failing case in two clicks" }).click();
  await expect(page).toHaveURL(/\/runs\/[^/]+$/);
  await page.locator("a[href*='/checks/']").first().click();
  await page.locator("section[aria-labelledby=failing] li a").first().click();
  await expect(page).toHaveURL(/\/cases\//);
});

test("about pages render and link to each other", async ({ page }) => {
  for (const [path, heading] of [
    ["/about", "About evalcore"],
    ["/about/architecture", "Architecture"],
    ["/about/options", "Options A, B and C"],
    ["/about/stack", "Stack, and why"],
    ["/about/decisions", "Decisions and cuts"],
    ["/about/conformance", "Conformance to the brief"],
  ] as const) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
  }
  await expect(page.getByRole("img", { name: /Deployment topology/ })).toHaveCount(0); // on architecture only
  await page.goto("/about/architecture");
  await expect(page.getByRole("img", { name: /Deployment topology/ })).toBeVisible();
});

test("home: targets and scores, test suites and the knowledge grid are on the home page", async ({ page }) => {
  await page.goto("/");
  for (const h of ["How to use it", "Targets and latest scores", "Test suites", "What it is built on, and why"]) {
    await expect(page.getByRole("heading", { level: 2, name: h })).toBeVisible();
  }
  // the seeded release has only the echo control: the section says so instead of inventing scores
  await expect(page.getByText(/only the echo control/)).toBeVisible();
  for (const card of ["Data, and why", "Models", "Architecture", "Honesty rules", "Security", "Testing and conformance"]) {
    await expect(page.getByRole("heading", { level: 3, name: card, exact: true })).toBeVisible();
  }
});
