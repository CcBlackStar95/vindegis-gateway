import http from "@/api/http";

const LONG_TIMEOUT = { timeout: 130000 };

function data(response) {
  return response.data;
}

export function getGatewayStatus() {
  return http.get("/gateway/status").then(data);
}

export function validateGateway() {
  return http.post("/gateway/validate", null, LONG_TIMEOUT).then(data);
}

export function applyGateway() {
  return http.post("/gateway/apply", null, LONG_TIMEOUT).then(data);
}
