import http from "@/api/http";

export function listGroups(search) {
  const params = search ? { search } : undefined;
  return http.get("/groups", { params }).then((response) => response.data);
}

export function getGroup(groupId) {
  return http.get(`/groups/${groupId}`).then((response) => response.data);
}

export function createGroup(payload) {
  return http.post("/groups", payload).then((response) => response.data);
}

export function deleteGroup(groupId) {
  return http.delete(`/groups/${groupId}`).then((response) => response.data);
}

export function putGroupRoles(groupId, roles) {
  return http
    .put(`/groups/${groupId}/roles`, { roles })
    .then((response) => response.data);
}

export function addGroupMember(groupId, userId) {
  return http
    .post(`/groups/${groupId}/members`, { user_id: userId })
    .then((response) => response.data);
}

export function removeGroupMember(groupId, userId) {
  return http
    .delete(`/groups/${groupId}/members/${userId}`)
    .then((response) => response.data);
}
