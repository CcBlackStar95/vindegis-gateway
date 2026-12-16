import http from "@/api/http";

export function searchUsers(search) {
  const params = search ? { search } : undefined;
  return http.get("/users", { params }).then((response) => response.data);
}

export function getUserRoles(userId) {
  return http.get(`/users/${userId}/roles`).then((response) => response.data);
}

export function putUserRoles(userId, roles) {
  return http.put(`/users/${userId}/roles`, { roles }).then((response) => response.data);
}

export function createUser(payload) {
  return http.post("/users", payload).then((response) => response.data);
}

export function updateUser(userId, payload) {
  return http.patch(`/users/${userId}`, payload).then((response) => response.data);
}

export function deleteUser(userId) {
  return http.delete(`/users/${userId}`).then((response) => response.data);
}

export function sendUserActionsEmail(userId, actions = ["UPDATE_PASSWORD"]) {
  return http
    .post(`/users/${userId}/send-actions-email`, { actions })
    .then((response) => response.data);
}

export function syncUsers() {
  return http.post("/users/sync").then((response) => response.data);
}
