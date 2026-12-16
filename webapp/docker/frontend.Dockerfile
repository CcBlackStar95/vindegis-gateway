# Build context: webapp/ (not webapp/frontend).
# Serves the built SPA with nginx and rewrites config.js from APP_* env vars.

FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS build

ARG VITE_BASE=/vindegis/
ENV VITE_BASE=$VITE_BASE

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine@sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10

COPY docker/nginx-main.conf /etc/nginx/nginx.conf
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY docker/frontend-entrypoint.sh /docker-entrypoint.d/40-runtime-config.sh
COPY docker/frontend-start.sh /usr/local/bin/frontend-start.sh
RUN sed -i 's/\r$//' /docker-entrypoint.d/40-runtime-config.sh /usr/local/bin/frontend-start.sh \
 && chmod +x /docker-entrypoint.d/40-runtime-config.sh /usr/local/bin/frontend-start.sh

COPY --from=build --chown=nginx:nginx /app/dist /usr/share/nginx/html

USER nginx

EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz

ENTRYPOINT ["/usr/local/bin/frontend-start.sh"]
CMD []
