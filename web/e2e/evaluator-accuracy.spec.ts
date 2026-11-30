import { expect, test } from "@playwright/test";

import { expectAccessible } from "./helpers";

test("the home page shows the evaluator's own accuracy from the API, per check on demand", async ({ page }) => {
  await page.goto("/");
  const section = page.locator("section", { has: page.getByRole("heading", { name: "How accurate is the evaluator?" }) });
  await expect(section).toBeVisible();
  await expect(section.getByText("RAG bot checks (Option A)")).toBeVisible();
  await expect(section.getByText("ML classifier checks (Option C)")).toBeVisible();
  await expect(section.getByText("Faults caught").first()).toBeVisible();
  await expect(section.getByText("Not measured by this benchmark")).toBeVisible();
  await section.getByText("Per check and per scenario").first().click();
  await expect(section.getByRole("table").first().getByRole("rowheader", { name: "context_recall", exact: true })).toBeVisible();
  await expectAccessible(page);
});
