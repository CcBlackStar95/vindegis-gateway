import http from "@/api/http";

const LONG_TIMEOUT = { timeout: 130000 };

function data(response) {
  return response.data;
}

export function listPresets() {
  return http.get("/presets").then(data);
}

export function listServices() {
  return http.get("/services").then(data);
}

export function getService(id) {
  return http.get(`/services/${id}`).then(data);
}

export function createService(payload) {
  return http.post("/services", payload).then(data);
}

export function updateService(id, payload) {
  return http.patch(`/services/${id}`, payload, LONG_TIMEOUT).then(data);
}

export function deleteService(id, version) {
  const params = version == null ? undefined : { version };
  return http.delete(`/services/${id}`, { params, ...LONG_TIMEOUT }).then(data);
}

export function replaceEnv(id, vars) {
  return http.put(`/services/${id}/env`, { vars }).then(data);
}

export function applyStackEnv(id) {
  return http.post(`/services/${id}/env/stack`, null, LONG_TIMEOUT).then(data);
}

export function deployService(id) {
  return http.post(`/services/${id}/deploy`, null, LONG_TIMEOUT).then(data);
}

export function startService(id) {
  return http.post(`/services/${id}/start`, null, LONG_TIMEOUT).then(data);
}

export function stopService(id) {
  return http.post(`/services/${id}/stop`, null, LONG_TIMEOUT).then(data);
}

export function restartService(id) {
  return http.post(`/services/${id}/restart`, null, LONG_TIMEOUT).then(data);
}

export function getServiceStatus(id) {
  return http.get(`/services/${id}/status`).then(data);
}

export function getServiceLogs(id, tail = 200) {
  return http.get(`/services/${id}/logs`, { params: { tail } }).then(data);
}
