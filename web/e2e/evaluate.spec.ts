import { expect, test } from "@playwright/test";

import { expectAccessible, signIn } from "./helpers";

const ECHO = "http://127.0.0.1:8797"; // started by playwright.config.ts, on the allow-list

test("signed out: the page asks to sign in and offers no form", async ({ page }) => {
  await page.goto("/evaluate");
  await expect(page.getByRole("heading", { level: 1, name: "Evaluate your model" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Run evaluation" })).toHaveCount(0);
});

test("a viewer sees why they cannot run, and the API refuses with 403", async ({ page }) => {
  await signIn(page, "victor");
  await page.goto("/evaluate");
  await expect(page.getByRole("heading", { name: "Runner role needed" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Run evaluation" })).toBeDisabled();
  const forced = await page.request.post("/api/runs", {
    data: { plugin: "echo", set: "echo@1", target: ECHO, target_version: "echo@1.0.0" },
    headers: { Origin: new URL(page.url()).origin },
  });
  expect(forced.status()).toBe(403);
});

test("a runner evaluates a target and reaches the report in one click", async ({ page }) => {
  await signIn(page, "rory");
  await page.goto("/evaluate");
  await expectAccessible(page);
  await page.getByText("Echo (smoke test)").click();
  await page.getByLabel("Target URL").fill(ECHO);
  await page.getByLabel("Target version").fill("echo_target@1.0.0");
  await page.getByRole("button", { name: "Run evaluation" }).click();
  await expect(page.getByText(/^Run [0-9a-f]{12} certified$/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Open the report" }).click();
  await expect(page).toHaveURL(/\/runs\/[0-9a-f]{12}$/);
  await expect(page.getByText("echo_target@1.0.0").first()).toBeVisible();
});

test("a target outside the allow-list is refused with evalcore's reason", async ({ page }) => {
  await signIn(page, "rory");
  await page.goto("/evaluate");
  await page.getByText("Echo (smoke test)").click();
  await page.getByLabel("Target URL").fill("http://127.0.0.1:9");
  await page.getByLabel("Target version").fill("x@1");
  await page.getByRole("button", { name: "Run evaluation" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /target not allowed/ })).toBeVisible();
});
