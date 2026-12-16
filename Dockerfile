# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

# =============================================================================
# Authenticating gateway: JWT (Authorization header / auth_token cookie) and
# OIDC browser login in front of any HTTP service or S3/MinIO.
# Routes live in routes.lua; auth/CORS/identity headers are the same for all.
# Runs unprivileged on port 8080; pair with --read-only and a /tmp tmpfs.
# =============================================================================

# -----------------------------------------------------------------------------
# Stage 1: Lua dependencies (perl is only needed by opm, not at runtime)
# -----------------------------------------------------------------------------
# Base image pinned by digest. OPM's index is stale for the two
# packages we care about: newest published openidc is 1.7.5 and newest session
# is 4.1.5, while openidc 1.9.3 requires session 4.2.0-1. Their dependencies are
# installed explicitly at pinned versions below (and checked against
# dependencies.lock); openidc and session come from pinned upstream tags.
FROM openresty/openresty:alpine@sha256:67f5110f14e1f51038f0adc19505a01b6868588692d22e291ccb3dd1dfcbeb04 AS lua-deps

ARG OPENIDC_VERSION=1.9.3
ARG OPENIDC_SHA256=d022bad4e339a83ebccf5d0e4c4710aaf85b31564e425a32da36aac7e073b7b3
ARG SESSION_VERSION=4.2.0
ARG SESSION_SHA256=4cda4eb3885175657fa3124db7b8e7020d78975e0db403d1135c5a2a736cad47

COPY dependencies.lock /tmp/dependencies.lock

RUN sed -i 's/\r$//' /tmp/dependencies.lock \
 && apk add --no-cache perl curl ca-certificates \
 && opm get fffonion/lua-resty-openssl=1.8.0 \
 && opm get openresty/lua-resty-string=0.11 \
 && opm get jkeys089/lua-resty-hmac=0.06 \
 && opm get cdbattags/lua-resty-jwt=0.3.2 \
 && opm get ledgetech/lua-resty-http=0.17.1 \
 && opm get hamishforbes/lua-ffi-zlib=0.6.0 \
 && opm list | awk '{print $1, $2}' | sort > /tmp/opm.installed \
 && diff -u /tmp/dependencies.lock /tmp/opm.installed \
 && mkdir -p /tmp/deps \
 && curl -fsSL "https://github.com/zmartzone/lua-resty-openidc/archive/refs/tags/v${OPENIDC_VERSION}.tar.gz" -o /tmp/deps/openidc.tgz \
 && echo "${OPENIDC_SHA256}  /tmp/deps/openidc.tgz" | sha256sum -c - \
 && curl -fsSL "https://github.com/bungle/lua-resty-session/archive/refs/tags/v${SESSION_VERSION}.tar.gz" -o /tmp/deps/session.tgz \
 && echo "${SESSION_SHA256}  /tmp/deps/session.tgz" | sha256sum -c - \
 && tar -xzf /tmp/deps/openidc.tgz -C /tmp/deps \
 && tar -xzf /tmp/deps/session.tgz -C /tmp/deps \
 && cp /tmp/deps/lua-resty-openidc-${OPENIDC_VERSION}/lib/resty/openidc.lua /usr/local/openresty/site/lualib/resty/openidc.lua \
 && cp /tmp/deps/lua-resty-session-${SESSION_VERSION}/lib/resty/session.lua /usr/local/openresty/site/lualib/resty/session.lua \
 && cp -R /tmp/deps/lua-resty-session-${SESSION_VERSION}/lib/resty/session /usr/local/openresty/site/lualib/resty/session \
 && rm -rf /tmp/deps

# -----------------------------------------------------------------------------
# Stage 2: runtime
# -----------------------------------------------------------------------------
FROM openresty/openresty:alpine@sha256:67f5110f14e1f51038f0adc19505a01b6868588692d22e291ccb3dd1dfcbeb04

ARG VERSION=0.1.0
LABEL org.opencontainers.image.title="Vindegis gateway" \
      org.opencontainers.image.version="${VERSION}"

RUN apk add --no-cache ca-certificates

COPY --from=lua-deps /usr/local/openresty/site /usr/local/openresty/site

# gateway code, config and the existing SigV4 helper (from your build context)
COPY lua/gateway    /usr/local/openresty/nginx/lua/gateway
COPY aws_signer.lua /usr/local/openresty/nginx/aws_signer.lua
COPY nginx.conf     /usr/local/openresty/nginx/conf/nginx.conf
COPY routes.lua     /usr/local/openresty/nginx/conf/routes.lua

# the sed strips CRLF in case the script was edited on Windows
COPY entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

# unprivileged: port 8080 needs no capability; pid and temp files
# live under /tmp, so the container can run with --read-only --cap-drop=ALL
USER nobody

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1

ENTRYPOINT ["/entrypoint.sh"]
