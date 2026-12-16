import { expect, test } from "@playwright/test";

import { deleteServiceBySlug, login } from "./helpers.js";

const slug = `e2e-ui-${Date.now().toString(36)}`;

test.describe("Vindegis admin panel", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test.afterAll(async () => {
    try {
      await deleteServiceBySlug(slug);
    } catch {
      // Best-effort cleanup; a failure here is reported in the run output.
    }
  });

  test("creates a route-only service and applies the routes", async ({ page }) => {
    await page.locator("[data-tour='nav-services']").click();
    await expect(page).toHaveURL(/\/vindegis\/services$/);

    await page.locator("[data-tour='create-service']").click();
    const dialog = page.locator("dialog[open]");
    await expect(dialog).toBeVisible();

    await page.locator("[data-form-tour='slug']").fill(slug);
    await page.locator("#sf-name").fill(`E2E ${slug}`);

    // Route-only service: create a route without deploying a container.
    await page.locator("#sf-managed").uncheck();

    await page.locator("#ep-0-port").fill("8000");
    await page.locator("#ep-0-prefix").fill(`/${slug}`);
    await page.locator("#ep-0-upstream").fill("http://webapp-backend:8000");

    await page.locator("[data-form-tour='save']").click();

    await expect(page.getByText(/service created/i)).toBeVisible();
    await expect(
      page.locator("tr.serviceTable__row", { hasText: slug }),
    ).toBeVisible();

    await page.locator("[data-tour='apply-routes']").click();
    await expect(page.getByText(/routes applied/i)).toBeVisible({
      timeout: 20_000,
    });
  });
});
