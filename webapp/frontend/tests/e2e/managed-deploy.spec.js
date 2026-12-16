import { execFileSync } from "node:child_process";

import { expect, test } from "@playwright/test";

import { deleteServiceBySlug, login } from "./helpers.js";

// Container deploy flow. Opt-in because it pulls/launches a container through
// the panel's Docker socket: run with E2E_DEPLOY=1. It uses a locally available
// image and a trivial static server so it does not depend on a network pull.
const ENABLED = process.env.E2E_DEPLOY === "1";
const slug = `e2e-dep-${Date.now().toString(36)}`;
const image = process.env.E2E_DEPLOY_IMAGE || "busybox:latest";
const command = process.env.E2E_DEPLOY_COMMAND || "httpd -f -p 8080 -h /";

test.describe("managed service deploy", () => {
  test.skip(!ENABLED, "set E2E_DEPLOY=1 to run the container deploy flow");

  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test.afterAll(async () => {
    try {
      await deleteServiceBySlug(slug);
    } catch {
      // ignored: fall through to the container cleanup below
    }
    try {
      execFileSync("docker", ["rm", "-f", `vindegis-${slug}`], { stdio: "ignore" });
    } catch {
      // container may already be gone
    }
  });

  test("creates a managed service, deploys the container, and applies routes", async ({
    page,
  }) => {
    await page.locator("[data-tour='nav-services']").click();
    await expect(page).toHaveURL(/\/vindegis\/services$/);

    await page.locator("[data-tour='create-service']").click();
    await expect(page.locator("dialog[open]")).toBeVisible();

    await page.locator("[data-form-tour='slug']").fill(slug);
    await page.locator("#sf-name").fill(`E2E ${slug}`);

    await expect(page.locator("#sf-managed")).toBeChecked();
    await page.locator("#sf-image").fill(image);

    // The container command lives under the advanced container section.
    await page.locator("details.serviceForm__advanced summary").click();
    await page.locator("#sf-command").fill(command);

    await page.locator("#ep-0-port").fill("8080");
    await page.locator("#ep-0-prefix").fill(`/${slug}`);
    await page.locator("#ep-0-upstream").fill(`http://vindegis-${slug}:8080`);

    await page.locator("[data-form-tour='save']").click();

    await expect(page.getByText(/service created/i)).toBeVisible();
    await expect(page.getByText(/container applied/i)).toBeVisible({
      timeout: 60_000,
    });
    await expect(
      page.locator("tr.serviceTable__row", { hasText: slug }),
    ).toBeVisible();

    await page.locator("[data-tour='apply-routes']").click();
    await expect(page.getByText(/routes applied/i)).toBeVisible({
      timeout: 20_000,
    });
  });
});
