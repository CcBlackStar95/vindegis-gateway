import http from "@/api/http";

export function getConfig() {
  return http.get("/config").then((response) => response.data);
}
