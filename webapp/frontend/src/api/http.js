import axios from "axios";

import { APP_API_BASE } from "@/config";

export const http = axios.create({
  baseURL: APP_API_BASE,
  timeout: 20000,
});

let accessTokenProvider = null;
let refreshHandler = null;

export function setAccessTokenProvider(provider) {
  accessTokenProvider = typeof provider === "function" ? provider : null;
}

export function setRefreshHandler(handler) {
  refreshHandler = typeof handler === "function" ? handler : null;
}

function applyAuthorization(config, token) {
  if (!token) return;
  config.headers = config.headers || {};
  config.headers.Authorization = `Bearer ${token}`;
}

http.interceptors.request.use(async (config) => {
  if (!accessTokenProvider) return config;
  try {
    const token = await accessTokenProvider();
    applyAuthorization(config, token);
  } catch {
    return config;
  }
  return config;
});

http.interceptors.response.use(
  (response) => response,
  async (error) => {
    const status = error?.response?.status;
    const config = error?.config;
    if (status !== 401 || !config || config.__authRetried || !refreshHandler) {
      return Promise.reject(error);
    }

    config.__authRetried = true;
    try {
      const token = await refreshHandler();
      if (!token) return Promise.reject(error);
      applyAuthorization(config, token);
      return await http.request(config);
    } catch {
      return Promise.reject(error);
    }
  },
);

export function normalizeError(error, fallback = "") {
  const response = error?.response;
  const status = response?.status ?? error?.status ?? 0;
  const data = response?.data;
  const detail = data?.detail;

  let code = data?.code || (typeof error?.error === "string" ? error.error : undefined);
  let message =
    data?.message || (typeof error?.error_description === "string" ? error.error_description : undefined);
  let field = data?.field;
  let payload = data ?? null;

  if (Array.isArray(detail)) {
    const first = detail[0] || {};
    code = code || "validation_error";
    message = first.msg || message;
    field =
      field || (Array.isArray(first.loc) ? first.loc.filter((part) => part !== "body").join(".") : undefined);
    payload = detail;
  } else if (detail && typeof detail === "object") {
    code = detail.code || code;
    message = detail.message || message;
    field = detail.field || field;
    payload = detail;
  } else if (typeof detail === "string") {
    message = detail;
  } else if (typeof data === "string") {
    message = data;
  }

  if (!code) {
    if (status === 401) code = "unauthorized";
    else if (status === 403) code = "forbidden";
    else if (status === 404) code = "not_found";
    else if (status === 409) code = "conflict";
    else if (status === 422) code = "validation_error";
    else if (status >= 500) code = "server_error";
    else if (!response && status === 0) code = error?.code || "network_error";
    else code = error?.code || "request_failed";
  }

  return {
    code,
    message: message || fallback || error?.message || code,
    field: field || null,
    status,
    payload,
  };
}

export default http;
