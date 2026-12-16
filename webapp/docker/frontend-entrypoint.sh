#!/bin/sh
# Runs from /docker-entrypoint.d/ before nginx starts: writes the runtime
# configuration the SPA loads as /config.js.
set -eu

: "${APP_BASE_PATH:=/}"
: "${APP_API_BASE:=/api}"
: "${APP_ENV:=Development}"
: "${APP_AUTH_URL:=}"
: "${APP_REALM:=vindegis}"
: "${APP_CLIENT_ID:=vindegis-admin}"
: "${APP_AUTH_SCOPE:=openid profile email}"
: "${APP_AUTH_REDIRECT_URI:=}"

escape() {
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

cat > /usr/share/nginx/html/config.js <<EOF
window.__ENV__ = {
  APP_BASE_PATH: "$(escape "$APP_BASE_PATH")",
  APP_API_BASE: "$(escape "$APP_API_BASE")",
  APP_ENV: "$(escape "$APP_ENV")",
  APP_AUTH_URL: "$(escape "$APP_AUTH_URL")",
  APP_REALM: "$(escape "$APP_REALM")",
  APP_CLIENT_ID: "$(escape "$APP_CLIENT_ID")",
  APP_AUTH_SCOPE: "$(escape "$APP_AUTH_SCOPE")",
  APP_AUTH_REDIRECT_URI: "$(escape "$APP_AUTH_REDIRECT_URI")"
};
EOF

echo "wrote /usr/share/nginx/html/config.js (auth: ${APP_AUTH_URL:-disabled})"
