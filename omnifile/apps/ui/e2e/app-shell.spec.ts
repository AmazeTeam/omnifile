import { expect, test } from "@playwright/test";

// One smoke test for this foundation pass: the shell boots and the nav
// works. Expand this suite once real screens exist to click through.
test("boots to the Search screen and navigates via the nav rail", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "Search" })).toBeVisible();

  await page.getByRole("link", { name: "Ask" }).click();
  await expect(page.getByRole("heading", { name: "Ask" })).toBeVisible();
});
