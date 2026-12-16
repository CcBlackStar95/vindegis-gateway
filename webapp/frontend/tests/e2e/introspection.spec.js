import { expect, test } from "@playwright/test";

import { CLIENT_ID, KC_URL, REALM } from "./helpers.js";

// Verifies the revocation question behind the accepted residual: when a user is
// disabled in Keycloak, does an already-issued access token introspect as
// inactive? This is an API-level probe (no browser); it is colocated with the
// UI suite because it shares the same dev-stack credentials and lifecycle.
const TOKEN_URL = `${KC_URL}/realms/${REALM}/protocol/openid-connect/token`;
const INTROSPECT_URL = `${TOKEN_URL}/introspect`;
const ADMIN_BASE = `${KC_URL}/admin/realms/${REALM}`;
const INTROSPECTION_CLIENT = {
  id: process.env.E2E_INTROSPECTION_CLIENT_ID || "vindegis-admin-service",
  secret:
    process.env.E2E_INTROSPECTION_CLIENT_SECRET || "dev-admin-service-secret",
};
const SUBJECT = {
  username: process.env.E2E_SUBJECT_USER || "dev",
  password: process.env.E2E_SUBJECT_PASSWORD || "dev",
};
const MASTER_ADMIN = {
  username: process.env.E2E_KC_ADMIN_USER || "admin",
  password: process.env.E2E_KC_ADMIN_PASSWORD || "admin",
};

// This probe mutates a real account (disable then re-enable). Only allow it
// against the local dev stack so pointing the suite at another realm cannot
// disable a production user with the default credentials.
function isLocalDevRealm() {
  try {
    const host = new URL(KC_URL).hostname;
    return (
      ["127.0.0.1", "localhost", "::1"].includes(host) &&
      REALM === "vindegis"
    );
  } catch {
    return false;
  }
}

async function postForm(url, params, headers = {}) {
  const response = await fetch(url, {
    method: "POST",
    headers: {
      "content-type": "application/x-www-form-urlencoded",
      ...headers,
    },
    body: new URLSearchParams(params),
  });
  if (!response.ok) {
    throw new Error(`${url} -> ${response.status} ${await response.text()}`);
  }
  return response.json();
}

function masterAdminToken() {
  return postForm(
    `${KC_URL}/realms/master/protocol/openid-connect/token`,
    {
      grant_type: "password",
      client_id: "admin-cli",
      username: MASTER_ADMIN.username,
      password: MASTER_ADMIN.password,
    },
  ).then((payload) => payload.access_token);
}

async function adminApi(token, path, init = {}) {
  return fetch(`${ADMIN_BASE}${path}`, {
    ...init,
    headers: {
      authorization: `Bearer ${token}`,
      "content-type": "application/json",
      ...(init.headers || {}),
    },
  });
}

async function introspect(accessToken) {
  const basic = Buffer.from(
    `${INTROSPECTION_CLIENT.id}:${INTROSPECTION_CLIENT.secret}`,
  ).toString("base64");
  return postForm(
    INTROSPECT_URL,
    { token: accessToken, token_type_hint: "access_token" },
    { authorization: `Basic ${basic}` },
  );
}

function setUserEnabled(admin, user, enabled) {
  return adminApi(admin, `/users/${user.id}`, {
    method: "PUT",
    body: JSON.stringify({ ...user, enabled }),
  });
}

// Safety net: re-enable the subject even if the test fails. A hard kill cannot
// run this, but the next run's known-enabled reset recovers it.
test.afterAll(async () => {
  if (!isLocalDevRealm()) return;
  try {
    const admin = await masterAdminToken();
    const search = await adminApi(
      admin,
      `/users?username=${encodeURIComponent(SUBJECT.username)}&exact=true`,
    );
    const users = await search.json();
    if (users[0]) await setUserEnabled(admin, users[0], true);
  } catch {
    // best effort: the in-test finally already re-enables on normal exit
  }
});

test("a disabled user's existing token introspects as inactive", async () => {
  test.skip(!isLocalDevRealm(), "refusing to mutate a non-local dev realm");
  const admin = await masterAdminToken();

  const search = await adminApi(
    admin,
    `/users?username=${encodeURIComponent(SUBJECT.username)}&exact=true`,
  );
  expect(search.ok, "user search succeeds").toBe(true);
  const users = await search.json();
  const user = users[0];
  expect(user, "seeded subject user exists").toBeTruthy();

  // Start from a known-enabled state.
  await setUserEnabled(admin, user, true);

  const issued = await postForm(TOKEN_URL, {
    grant_type: "password",
    client_id: CLIENT_ID,
    username: SUBJECT.username,
    password: SUBJECT.password,
  });
  const token = issued.access_token;

  const before = await introspect(token);
  console.log(`INTROSPECTION before disable: active=${before.active}`);

  try {
    const disable = await setUserEnabled(admin, user, false);
    expect(disable.ok, "disable user succeeds").toBe(true);

    const after = await introspect(token);
    console.log(`INTROSPECTION after disable: active=${after.active}`);

    expect(before.active, "token is active before disabling").toBe(true);
    expect(
      after.active,
      "a disabled user's existing token must introspect as inactive",
    ).toBe(false);
  } finally {
    await setUserEnabled(admin, user, true);
  }
});
