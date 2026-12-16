import http from "@/api/http";

export function listAudit({ service, actor, action, result, limit, offset } = {}) {
  const params = {};
  if (service) params.service = service;
  if (actor) params.actor = actor;
  if (action) params.action = action;
  if (result) params.result = result;
  if (limit !== undefined) params.limit = limit;
  if (offset !== undefined) params.offset = offset;

  return http.get("/audit", { params }).then((response) => response.data);
}
