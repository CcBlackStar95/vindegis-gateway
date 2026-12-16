export const DEFAULT_ENDPOINT_NAME = "default";

export function publicEndpointUrl(base, prefix) {
  const root = String(base || "").trim().replace(/\/+$/, "");
  const path = String(prefix || "").trim();
  if (!root || !path.startsWith("/")) return "";
  return `${root}${path.endsWith("/") ? path : `${path}/`}`;
}

export function optionalInteger(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === "string" && value.trim() === "") return null;
  const number = Number(value);
  return Number.isInteger(number) ? number : null;
}

export function endpointRateLimit(endpoint) {
  return {
    rps: optionalInteger(endpoint?.rate_limit_rps),
    burst: optionalInteger(endpoint?.rate_limit_burst),
  };
}

export function serviceEndpoints(service) {
  if (Array.isArray(service?.endpoints) && service.endpoints.length) {
    return service.endpoints;
  }

  const route = service?.route;
  if (!route) return [];

  return [
    {
      ...route,
      id: null,
      name: DEFAULT_ENDPOINT_NAME,
      internal_port: service?.internal_port ?? 0,
      tunnel_enabled: Boolean(service?.tunnel_enabled),
      tunnel_name: service?.tunnel_enabled ? service?.slug || null : null,
    },
  ];
}

export function defaultServiceEndpoint(service) {
  const endpoints = serviceEndpoints(service);
  return (
    endpoints.find((endpoint) => endpoint.name === DEFAULT_ENDPOINT_NAME) ||
    endpoints[0] ||
    null
  );
}

export function openableServiceEndpoint(service) {
  const endpoints = serviceEndpoints(service).filter(
    (endpoint) => endpoint.prefix && ["http", "ws", "s3"].includes(endpoint.kind),
  );
  return (
    endpoints.find((endpoint) => endpoint.kind === "http") ||
    endpoints.find((endpoint) => endpoint.name === DEFAULT_ENDPOINT_NAME) ||
    endpoints[0] ||
    null
  );
}

export function secondaryServiceEndpoints(service) {
  return serviceEndpoints(service).filter(
    (endpoint) => endpoint.name !== DEFAULT_ENDPOINT_NAME,
  );
}
