const runtimeEnv = (typeof window !== "undefined" && window.__ENV__) || {};
const buildEnv = import.meta.env || {};

// Runtime values (window.__ENV__, written by the container entrypoint) win when
// non-empty; Vite dev variables are only fallbacks, so a production build
// without VITE_APP_* variables keeps the previous behaviour and never bakes a
// development auth URL into the bundle.
function resolved(runtimeValue, buildValue) {
  if (typeof runtimeValue === "string" && runtimeValue.trim() !== "") return runtimeValue;
  return typeof buildValue === "string" ? buildValue : "";
}

const basePath = resolved(runtimeEnv.APP_BASE_PATH, buildEnv.VITE_APP_BASE_PATH) || "/";
const apiBaseValue = resolved(runtimeEnv.APP_API_BASE, buildEnv.VITE_APP_API_BASE);
const environment = resolved(runtimeEnv.APP_ENV, buildEnv.VITE_APP_ENV) || "Development";
const authUrl = resolved(runtimeEnv.APP_AUTH_URL, buildEnv.VITE_APP_AUTH_URL);
const realm = resolved(runtimeEnv.APP_REALM, buildEnv.VITE_APP_REALM) || "vindegis";
const clientId =
  resolved(runtimeEnv.APP_CLIENT_ID, buildEnv.VITE_APP_CLIENT_ID) || "vindegis-admin";
const authScope =
  resolved(runtimeEnv.APP_AUTH_SCOPE, buildEnv.VITE_APP_AUTH_SCOPE) || "openid profile email";
const authRedirectUri = resolved(
  runtimeEnv.APP_AUTH_REDIRECT_URI,
  buildEnv.VITE_APP_AUTH_REDIRECT_URI,
);

function normalizeBase(value) {
  if (!value) return "/";
  let base = value.startsWith("/") ? value : "/" + value;
  if (!base.endsWith("/")) base += "/";
  return base;
}

function apiBase(base, explicit) {
  if (explicit) return explicit.replace(/\/$/, "");
  return base === "/" ? "/api" : base.replace(/\/$/, "") + "/api";
}

function defaultRedirectUri(base) {
  if (typeof window === "undefined") return base;
  return new URL(base, window.location.origin).toString();
}

export const APP_BASE_PATH = normalizeBase(basePath);
export const APP_API_BASE = apiBase(APP_BASE_PATH, apiBaseValue);
export const APP_ENV = environment;

export const AUTH = {
  url: (authUrl || "").trim().replace(/\/+$/, ""),
  realm,
  clientId,
  scope: authScope,
  redirectUri: authRedirectUri || defaultRedirectUri(APP_BASE_PATH),
};

AUTH.enabled = Boolean(AUTH.url);
