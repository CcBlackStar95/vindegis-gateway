export function formatDate(value, locale = "en") {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export function statusTone(status) {
  return (
    {
      running: "ok",
      partial: "warn",
      stopped: "muted",
      unknown: "muted",
      deployed: "ok",
      warning: "warn",
      error: "err",
      failed: "err",
      succeeded: "ok",
    }[status] || "muted"
  );
}

export function statusKey(status) {
  return ["running", "partial", "stopped", "unknown"].includes(status)
    ? `status.${status}`
    : ["warning", "error"].includes(status)
      ? `status.${status}`
      : "status.unknown";
}

export function gatewayHealthKey(health) {
  if (health === "ok") return "status.healthOk";
  if (health === "error") return "status.healthError";
  return "status.healthUnknown";
}

export function gatewayHealthTone(health) {
  if (health === "ok") return "ok";
  if (health === "error") return "err";
  return "muted";
}

export function auditActionKey(action) {
  const code = String(action || "").trim();
  if (!code) return "audit.actions.unknown";
  return `audit.actions.${code.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_|_$/g, "")}`;
}

export function prettifyCode(value) {
  const text = String(value || "").trim();
  if (!text) return "";
  return text
    .replace(/[._-]+/g, " ")
    .replace(/\s+/g, " ")
    .replace(/^./, (char) => char.toUpperCase());
}
