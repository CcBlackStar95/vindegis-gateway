import http from "@/api/http";

export function getSettings() {
  return http.get("/settings").then((response) => response.data);
}
