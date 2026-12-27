import { expect, test } from "@playwright/test";

test("explores the naive fix, shows live progress and replays the failure", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (message) => {
    if (["error", "warning"].includes(message.type())) problems.push(message.text());
  });
  page.on("pageerror", (error) => problems.push(error.message));

  await page.goto("/explorer");
  await expect(page.getByText("No explorations yet")).toBeVisible();
  await page.getByRole("button", { name: "Explore" }).click();

  // Progress arrives over the event stream while the merchant is being tested.
  await expect(page.getByText("Running now")).toBeVisible();
  await expect(page.getByRole("progressbar")).toBeVisible();

  await expect(page.getByText("Shortest failing sequence")).toBeVisible({ timeout: 90_000 });
  const position = page.getByLabel("Recorded observation");
  await position.fill("0");
  await expect(position).toHaveAttribute("aria-valuetext", /^1 of /);
  await page.getByRole("button", { name: "Next observation" }).click();
  await expect(position).toHaveAttribute("aria-valuetext", /^2 of /);
  await expect(page.locator(".replay-verdict")).toContainText("VERIFIED FAIL");
  await expect(page.locator(".replay-code")).toBeVisible();

  // The result is stored, so a reload brings it back.
  await page.reload();
  await expect(page.getByText("Shortest failing sequence")).toBeVisible();
  expect(problems).toEqual([]);
});
