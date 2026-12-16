import { expect } from "@playwright/test";

export const BASE_URL = process.env.E2E_BASE_URL || "http://127.0.0.1:8090";
export const KC_URL = process.env.E2E_KC_URL || "http://127.0.0.1:8081";
export const API_URL = process.env.E2E_API_URL || "http://127.0.0.1:8000";
export const REALM = process.env.E2E_REALM || "vindegis";
export const CLIENT_ID = process.env.E2E_CLIENT_ID || "vindegis-admin";
export const ADMIN = {
  username: process.env.E2E_ADMIN_USER || "admin",
  password: process.env.E2E_ADMIN_PASSWORD || "admin",
};

const BASE_ORIGIN = new URL(BASE_URL).origin;

// Logs in through the real Keycloak login page. Safe to call when a session
// already exists: it just waits for the panel shell if no login form appears.
export async function login(page, user = ADMIN) {
  await page.goto("/vindegis/");
  await page.waitForLoadState("domcontentloaded");

  const username = page.locator("#username");
  try {
    await username.waitFor({ state: "visible", timeout: 15_000 });
  } catch {
    // Already authenticated (check-sso): no login form.
  }
  if (await username.isVisible().catch(() => false)) {
    await username.fill(user.username);
    await page.locator("#password").fill(user.password);
    await page.locator("#kc-login").click();
  }

  await page.waitForURL((url) => url.origin === BASE_ORIGIN, { timeout: 30_000 });
  await expect(page.locator("[data-tour='nav-services']")).toBeVisible({
    timeout: 30_000,
  });
}

// Password grant is enabled on the public `vindegis-admin` dev client, which
// lets the tests clean up rows through the API without driving the UI.
export async function adminToken() {
  const body = new URLSearchParams({
    grant_type: "password",
    client_id: CLIENT_ID,
    username: ADMIN.username,
    password: ADMIN.password,
  });
  const response = await fetch(
    `${KC_URL}/realms/${REALM}/protocol/openid-connect/token`,
    {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body,
    },
  );
  if (!response.ok) {
    throw new Error(
      `admin token failed: ${response.status} ${await response.text()}`,
    );
  }
  return (await response.json()).access_token;
}

export async function listServices(token) {
  const response = await fetch(`${API_URL}/api/services`, {
    headers: { authorization: `Bearer ${token}` },
  });
  if (!response.ok) throw new Error(`list services failed: ${response.status}`);
  const data = await response.json();
  return Array.isArray(data) ? data : (data.items ?? []);
}

export async function deleteServiceBySlug(slug) {
  const token = await adminToken();
  const services = await listServices(token);
  const match = services.find((service) => service.slug === slug);
  if (!match) return;
  await fetch(`${API_URL}/api/services/${match.id}`, {
    method: "DELETE",
    headers: { authorization: `Bearer ${token}` },
  });
}
