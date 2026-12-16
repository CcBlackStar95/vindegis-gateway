import Keycloak from "keycloak-js";
import { computed, ref, shallowRef } from "vue";
import { defineStore } from "pinia";

import http, {
  normalizeError,
  setAccessTokenProvider,
  setRefreshHandler,
} from "@/api/http";
import { AUTH } from "@/config";

const PANEL_RANK = { viewer: 1, operator: 2, admin: 3 };

function roleRank(role) {
  const name = String(role).toLowerCase();
  if (name.startsWith("svc-")) return 0;
  const match = name.match(/(?:^|[-_.:/])(admin|operator|viewer)$/);
  return match ? PANEL_RANK[match[1]] : 0;
}

function appUrl() {
  if (typeof window === "undefined") return AUTH.redirectUri;
  const url = new URL(window.location.href);
  url.search = "";
  url.hash = "";
  return url.toString();
}

const OAUTH_CALLBACK_PARAMS = ["code", "state", "session_state", "iss"];

function cleanOAuthCallback() {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  let changed = false;

  for (const name of OAUTH_CALLBACK_PARAMS) {
    if (url.searchParams.has(name)) {
      url.searchParams.delete(name);
      changed = true;
    }
  }

  const fragment = url.hash.replace(/^#/, "");
  if (fragment && !fragment.startsWith("/") && fragment.includes("=")) {
    const hashParams = new URLSearchParams(fragment);
    const present = OAUTH_CALLBACK_PARAMS.filter((name) => hashParams.has(name));
    if (present.length) {
      for (const name of present) hashParams.delete(name);
      const rest = hashParams.toString();
      url.hash = rest ? `#${rest}` : "";
      changed = true;
    }
  }

  if (!changed) return;
  window.history.replaceState(
    window.history.state,
    "",
    `${url.pathname}${url.search}${url.hash}`,
  );
}

export const useAuthStore = defineStore("auth", () => {
  const keycloak = shallowRef(null);
  const identity = ref(null);
  const initialized = ref(false);
  const loading = ref(false);
  const error = ref("");
  const authenticated = ref(false);

  const keycloakEnabled = AUTH.enabled;
  let accessToken = null;
  let ensurePromise = null;
  let refreshPromise = null;
  let loginPromise = null;

  const isAdmin = computed(() => hasRole("admin"));
  const isOperator = computed(() => hasRole("operator"));
  const isViewer = computed(() => hasRole("viewer"));
  const role = computed(() => {
    if (isAdmin.value) return "admin";
    if (isOperator.value) return "operator";
    if (isViewer.value) return "viewer";
    return "";
  });

  const displayName = computed(() => {
    const current = identity.value;
    if (!current) return "";
    return current.name || current.username || current.email || current.sub || "";
  });

  const initials = computed(() => {
    const name = displayName.value.trim();
    if (!name) return "";
    const parts = name.split(/\s+/).filter(Boolean);
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  });

  function hasRole(level) {
    const required = PANEL_RANK[level] || 0;
    if (!required) return false;
    const roles = identity.value?.roles || [];
    return roles.some((item) => roleRank(item) >= required);
  }

  function clearIdentity() {
    identity.value = null;
    authenticated.value = false;
    accessToken = null;
  }

  async function loadIdentity() {
    const { data } = await http.get("/me");
    identity.value = {
      sub: data.sub,
      username: data.username || null,
      email: data.email || null,
      name: data.name || null,
      roles: Array.isArray(data.roles) ? data.roles : [],
      dev: Boolean(data.dev),
    };
    authenticated.value = true;
    error.value = "";
    accessToken = accessToken || null;
    return identity.value;
  }

  function createKeycloak() {
    const kc = new Keycloak({
      url: AUTH.url,
      realm: AUTH.realm,
      clientId: AUTH.clientId,
    });

    kc.onAuthSuccess = () => {
      accessToken = kc.token || null;
    };
    kc.onAuthRefreshSuccess = () => {
      accessToken = kc.token || null;
    };
    kc.onAuthRefreshError = () => {
      accessToken = null;
      authenticated.value = false;
    };
    kc.onAuthLogout = () => {
      clearIdentity();
    };
    kc.onTokenExpired = () => {
      refresh().catch(() => {});
    };

    keycloak.value = kc;
    return kc;
  }

  async function initializeKeycloak() {
    const kc = keycloak.value || createKeycloak();
    const signedIn = await kc.init({
      onLoad: "check-sso",
      flow: "standard",
      pkceMethod: "S256",
      checkLoginIframe: false,
      redirectUri: AUTH.redirectUri,
      scope: AUTH.scope,
    });

    cleanOAuthCallback();

    authenticated.value = Boolean(signedIn);
    accessToken = signedIn ? kc.token || null : null;

    if (!signedIn) return;
    try {
      await loadIdentity();
    } catch (err) {
      error.value = normalizeError(err).message;
    }
  }

  async function ensure() {
    if (initialized.value) return identity.value;
    if (ensurePromise) return ensurePromise;

    ensurePromise = (async () => {
      loading.value = true;
      error.value = "";
      try {
        if (!AUTH.enabled) {
          try {
            await loadIdentity();
          } catch (err) {
            authenticated.value = false;
            identity.value = null;
            error.value = normalizeError(err).message;
          }
          return identity.value;
        }
        await initializeKeycloak();
        return identity.value;
      } catch (err) {
        error.value = normalizeError(err).message;
        authenticated.value = false;
        return identity.value;
      } finally {
        initialized.value = true;
        loading.value = false;
        ensurePromise = null;
      }
    })();

    return ensurePromise;
  }

  async function retry() {
    error.value = "";
    if (AUTH.enabled && keycloak.value && authenticated.value) {
      loading.value = true;
      try {
        await loadIdentity();
      } catch (err) {
        error.value = normalizeError(err).message;
      } finally {
        initialized.value = true;
        loading.value = false;
      }
      return identity.value;
    }

    initialized.value = false;
    if (AUTH.enabled) {
      keycloak.value = null;
      accessToken = null;
      authenticated.value = false;
    }
    ensurePromise = null;
    return ensure();
  }

  async function login() {
    if (!AUTH.enabled) return null;
    if (loginPromise) return loginPromise;

    const kc = keycloak.value || createKeycloak();
    loginPromise = (async () => {
      try {
        await kc.login({ redirectUri: appUrl() });
      } catch (err) {
        error.value = normalizeError(err).message;
        throw err;
      } finally {
        loginPromise = null;
      }
    })();

    return loginPromise;
  }

  async function logout() {
    const kc = keycloak.value;
    error.value = "";
    clearIdentity();

    if (!AUTH.enabled) {
      initialized.value = false;
      return ensure();
    }

    initialized.value = false;
    if (!kc) return null;
    try {
      await kc.logout({ redirectUri: AUTH.redirectUri });
    } catch (err) {
      error.value = normalizeError(err).message;
      throw err;
    }
    return null;
  }

  async function refresh() {
    if (!AUTH.enabled || !keycloak.value) return null;
    if (refreshPromise) return refreshPromise;

    const kc = keycloak.value;
    refreshPromise = (async () => {
      try {
        await kc.updateToken(30);
        accessToken = kc.token || null;
        authenticated.value = Boolean(accessToken) && Boolean(kc.authenticated);
        if (!accessToken) throw new Error("refresh_failed");
        return accessToken;
      } catch (err) {
        accessToken = null;
        authenticated.value = false;
        throw err;
      } finally {
        refreshPromise = null;
      }
    })();

    return refreshPromise;
  }

  setAccessTokenProvider(async () => {
    if (AUTH.enabled && keycloak.value?.token && keycloak.value.isTokenExpired(10)) {
      try {
        await refresh();
      } catch {
        return null;
      }
    }
    return keycloak.value?.token || accessToken;
  });

  setRefreshHandler(async () => {
    try {
      return await refresh();
    } catch {
      return null;
    }
  });

  return {
    keycloak,
    identity,
    initialized,
    loading,
    error,
    authenticated,
    keycloakEnabled,
    isAdmin,
    isOperator,
    isViewer,
    role,
    displayName,
    initials,
    hasRole,
    ensure,
    retry,
    login,
    logout,
    refresh,
    cleanOAuthCallback,
  };
});
