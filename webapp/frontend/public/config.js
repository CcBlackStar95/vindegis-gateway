// Runtime configuration, replaced by the container entrypoint in deployments.
// Keep this file free of build-time imports: it is loaded before the bundle.
window.__ENV__ = {
  APP_BASE_PATH: "/",
  APP_API_BASE: "",
  APP_ENV: "Development",
  APP_AUTH_URL: "",
  APP_REALM: "vindegis",
  APP_CLIENT_ID: "vindegis-admin"
};
