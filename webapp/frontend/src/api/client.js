import http from "@/api/http";

export async function fetchClientCompose() {
  try {
    const response = await http.get("/client/compose", { responseType: "text" });
    return response.data;
  } catch (error) {
    const data = error?.response?.data;
    if (typeof data === "string") {
      try {
        error.response.data = JSON.parse(data);
      } catch {
        // keep the raw body; normalizeError shows it as the message
      }
    }
    throw error;
  }
}
