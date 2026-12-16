#!/bin/sh
set -e

# ---------------------------------------------------------------------------
# 1. Combined CA bundle (nginx: lua_ssl_trusted_certificate)
# ---------------------------------------------------------------------------
echo "Preparing combined CA bundle..."

COMBINED_CA=/tmp/combined-ca.crt

if [ -f /certs/CA.crt ]; then
    echo "Custom CA found, merging..."
    cat /etc/ssl/certs/ca-certificates.crt /certs/CA.crt > "$COMBINED_CA"
else
    echo "No custom CA found, using system bundle only..."
    cp /etc/ssl/certs/ca-certificates.crt "$COMBINED_CA"
fi

echo "Combined CA bundle created at $COMBINED_CA"

# ---------------------------------------------------------------------------
# 2. DNS resolver for runtime upstream resolution
#    (override with RESOLVER=ip; default: first nameserver in /etc/resolv.conf)
# ---------------------------------------------------------------------------
NS="${RESOLVER:-$(awk '/^nameserver/ {print $2; exit}' /etc/resolv.conf 2>/dev/null)}"
NS="${NS:-127.0.0.11}"
case "$NS" in *:*) NS="[$NS]" ;; esac        # IPv6 literals need brackets
echo "resolver $NS valid=30s ipv6=off;" > /tmp/gateway-resolver.conf
echo "Using DNS resolver $NS"

# ---------------------------------------------------------------------------
# 3. Real client address and rate limiting
#    TRUSTED_PROXIES: comma-separated load-balancer CIDRs; only these may set
#    X-Forwarded-For (never 0.0.0.0/0 in production).
#    RATE_LIMIT_RPS / RATE_LIMIT_BURST: per-address request rate; "off" disables.
# ---------------------------------------------------------------------------
: > /tmp/gateway-realip.conf
# Only a direct peer in TRUSTED_PROXIES may set forwarded headers. geo keys on
# $realip_remote_addr (the direct peer), not $remote_addr (which realip rewrites
# to the client from X-Forwarded-For).
{
    echo 'geo $realip_remote_addr $gw_trusted_proxy {'
    echo '    default 0;'
} > /tmp/gateway-trusted-proxies.conf
if [ -n "${TRUSTED_PROXIES:-}" ]; then
    set -f    # no pathname expansion on CIDR entries
    for cidr in $(echo "$TRUSTED_PROXIES" | tr ',' ' '); do
        case "$cidr" in
            *[!0-9A-Fa-f:./]*)
                echo "TRUSTED_PROXIES: invalid entry '${cidr}'" >&2
                exit 1
                ;;
        esac
        printf 'set_real_ip_from %s;\n' "$cidr" >> /tmp/gateway-realip.conf
        printf '    %s 1;\n' "$cidr" >> /tmp/gateway-trusted-proxies.conf
    done
    set +f
    {
        echo "real_ip_header X-Forwarded-For;"
        echo "real_ip_recursive on;"
    } >> /tmp/gateway-realip.conf
    echo "Trusting X-Forwarded-For from: $TRUSTED_PROXIES"
fi
echo '}' >> /tmp/gateway-trusted-proxies.conf

RPS="${RATE_LIMIT_RPS:-50}"
BURST="${RATE_LIMIT_BURST:-100}"
ZONE=/tmp/gateway-ratelimit-zone.conf
PARAMS=/tmp/gateway-ratelimit-params.conf
if [ "$RPS" = "off" ]; then
    : > "$ZONE"
    : > "$PARAMS"
    echo "Rate limiting disabled (RATE_LIMIT_RPS=off)"
else
    case "$RPS" in
        ''|*[!0-9]*) echo "RATE_LIMIT_RPS must be a positive integer or 'off' (got '${RPS}')" >&2; exit 1 ;;
    esac
    case "$BURST" in
        ''|*[!0-9]*) echo "RATE_LIMIT_BURST must be a non-negative integer (got '${BURST}')" >&2; exit 1 ;;
    esac
    if [ "$RPS" -le 0 ]; then
        echo "RATE_LIMIT_RPS must be greater than 0 (or 'off')" >&2
        exit 1
    fi
    printf 'limit_req_zone $binary_remote_addr zone=per_ip:10m rate=%sr/s;\n' "$RPS" > "$ZONE"
    printf 'limit_req zone=per_ip burst=%s nodelay;\n' "$BURST" > "$PARAMS"
    echo "Rate limit: ${RPS}r/s, burst ${BURST} (per client address)"
fi

# ---------------------------------------------------------------------------
# 4. Session secret. Whoever knows it can forge a login session (it encrypts the
#    session cookie), so there is NO default baked into the image: if it is not
#    provided, a random one is generated for this container. Sessions then end
#    with the container and do not work across replicas: set SESSION_SECRET.
# ---------------------------------------------------------------------------
# Match util.truthy in Lua: lowercase, then true/1/yes.
STRICT_VALUE=$(printf '%s' "${GATEWAY_STRICT_STARTUP:-}" | tr '[:upper:]' '[:lower:]')
NO_AUTH_VALUE=$(printf '%s' "${NO_AUTH:-}" | tr '[:upper:]' '[:lower:]')
case "$STRICT_VALUE" in
    true|1|yes) STRICT_STARTUP=1 ;;
    *) STRICT_STARTUP=0 ;;
esac
case "$NO_AUTH_VALUE" in
    true|1|yes) NO_AUTH_ON=1 ;;
    *) NO_AUTH_ON=0 ;;
esac

# Reject the shipped placeholders and trivially short values in strict mode.
# A known session/upstream/tunnel secret is as good as no secret at all.
check_strong_secret() {
    name="$1"
    value="$2"
    [ -z "$value" ] && return 0
    lower=$(printf '%s' "$value" | tr '[:upper:]' '[:lower:]')
    case "$lower" in
        *generate-a-*|*change-me*|*changeme*|*replace-with*|*replace-the*|*example*|*placeholder*|*your-secret*)
            echo "GATEWAY_STRICT_STARTUP rejects the placeholder $name; generate a real value with: openssl rand -hex 32" >&2
            exit 1
            ;;
    esac
    if [ "${#value}" -lt 16 ]; then
        echo "GATEWAY_STRICT_STARTUP requires $name to be at least 16 characters (32 random bytes is recommended)" >&2
        exit 1
    fi
}
if [ "$STRICT_STARTUP" = "1" ]; then
    if [ "$NO_AUTH_ON" = "1" ]; then
        echo "GATEWAY_STRICT_STARTUP forbids NO_AUTH=true: authentication cannot be disabled in a standalone/production deployment" >&2
        exit 1
    fi
    if [ -z "${SESSION_SECRET:-}" ]; then
        echo "GATEWAY_STRICT_STARTUP requires SESSION_SECRET (generate one with: openssl rand -hex 32)" >&2
        exit 1
    fi
    check_strong_secret SESSION_SECRET "$SESSION_SECRET"
    check_strong_secret GATEWAY_UPSTREAM_SECRET "${GATEWAY_UPSTREAM_SECRET:-}"
    check_strong_secret GATEWAY_TUNNEL_SECRET "${GATEWAY_TUNNEL_SECRET:-}"
    if [ -n "${GATEWAY_UPSTREAM_SECRET:-}" ] && [ -n "${GATEWAY_TUNNEL_SECRET:-}" ] \
        && [ "$GATEWAY_UPSTREAM_SECRET" = "$GATEWAY_TUNNEL_SECRET" ]; then
        echo "GATEWAY_STRICT_STARTUP requires GATEWAY_TUNNEL_SECRET to differ from GATEWAY_UPSTREAM_SECRET" >&2
        exit 1
    fi
    for cidr in $(echo "${TRUSTED_PROXIES:-}" | tr ',' ' '); do
        case "$cidr" in
            0.0.0.0/0|::/0)
                echo "GATEWAY_STRICT_STARTUP forbids TRUSTED_PROXIES=${cidr}: any peer could spoof X-Forwarded-*" >&2
                exit 1
                ;;
        esac
    done
fi
if [ -z "${SESSION_SECRET:-}" ]; then
    SESSION_SECRET=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
    export SESSION_SECRET
    echo "WARNING: SESSION_SECRET not set; generated a random one for this container." >&2
    echo "         Login sessions will not survive a restart or work across replicas." >&2
fi

# ---------------------------------------------------------------------------
# 5. Worker processes (NGINX_WORKERS=<n>|auto)
# ---------------------------------------------------------------------------
case "${NGINX_WORKERS:-auto}" in
    auto|[1-9]|[1-9][0-9]) ;;
    *) echo "NGINX_WORKERS must be 'auto' or a number, got '${NGINX_WORKERS}'" >&2; exit 1 ;;
esac
echo "worker_processes ${NGINX_WORKERS:-auto};" > /tmp/gateway-main.conf

# ---------------------------------------------------------------------------
# 6. Stream idle timeout (STREAM_IDLE_TIMEOUT)
#    Both directions of an upgraded/stream connection (proxy_send_timeout and
#    proxy_read_timeout in @gw_stream). Valid nginx time value:
#    ^[0-9]+(ms|s|m|h|d)?$ and strictly positive. A bare number means seconds.
#    Default 1h preserves the previous hardcoded stream behaviour.
# ---------------------------------------------------------------------------
STREAM_TIMEOUT="${STREAM_IDLE_TIMEOUT:-1h}"
case "$STREAM_TIMEOUT" in
    *[!0-9]*)
        STREAM_TIMEOUT_NUM="${STREAM_TIMEOUT%%[!0-9]*}"
        STREAM_TIMEOUT_UNIT="${STREAM_TIMEOUT#"$STREAM_TIMEOUT_NUM"}"
        ;;
    *)
        STREAM_TIMEOUT_NUM="$STREAM_TIMEOUT"
        STREAM_TIMEOUT_UNIT=""
        ;;
esac
case "$STREAM_TIMEOUT_NUM" in
    ''|*[!0-9]*) STREAM_TIMEOUT_VALID=0 ;;
    *) STREAM_TIMEOUT_VALID=1 ;;
esac
case "$STREAM_TIMEOUT_UNIT" in
    ''|ms|s|m|h|d) ;;
    *) STREAM_TIMEOUT_VALID=0 ;;
esac
if [ "$STREAM_TIMEOUT_VALID" = "1" ]; then
    # Reject zero in any unit (0, 00, 0s, 0ms, ...).
    STREAM_TIMEOUT_DIGITS=$(printf '%s' "$STREAM_TIMEOUT_NUM" | sed 's/^0*//')
    [ -n "$STREAM_TIMEOUT_DIGITS" ] || STREAM_TIMEOUT_VALID=0
fi
if [ "$STREAM_TIMEOUT_VALID" != "1" ]; then
    echo "STREAM_IDLE_TIMEOUT must be a positive nginx time value matching [0-9]+(ms|s|m|h|d)? (got '${STREAM_TIMEOUT}')" >&2
    exit 1
fi
{
    echo "proxy_send_timeout ${STREAM_TIMEOUT};"
    echo "proxy_read_timeout ${STREAM_TIMEOUT};"
} > /tmp/gateway-stream-timeout.conf
echo "Stream idle timeout: ${STREAM_TIMEOUT} (STREAM_IDLE_TIMEOUT; default 1h)"

# ---------------------------------------------------------------------------
# Metrics access: loopback by default. Private ranges are an opt-in because
# container platforms can present host-published clients as private addresses;
# explicit CIDRs are validated and a wildcard is refused.
# ---------------------------------------------------------------------------
{
    echo 'allow 127.0.0.1;'
    echo 'allow ::1;'
} > /tmp/gateway-metrics-allow.conf
METRICS_PRIVATE="$(printf '%s' "${METRICS_ALLOW_PRIVATE:-}" | tr 'A-Z' 'a-z')"
case "$METRICS_PRIVATE" in
    1|true|yes)
        {
            echo 'allow 10.0.0.0/8;'
            echo 'allow 172.16.0.0/12;'
            echo 'allow 192.168.0.0/16;'
        } >> /tmp/gateway-metrics-allow.conf
        echo "Metrics: private ranges allowed (METRICS_ALLOW_PRIVATE)"
        ;;
esac
if [ -n "${METRICS_ALLOW_CIDRS:-}" ]; then
    set -f    # no pathname expansion on CIDR entries
    for cidr in $(echo "$METRICS_ALLOW_CIDRS" | tr ',' ' '); do
        case "$cidr" in
            *[!0-9A-Fa-f:./]*)
                echo "METRICS_ALLOW_CIDRS: invalid entry '${cidr}'" >&2
                exit 1
                ;;
            0.0.0.0/0|::/0)
                echo "METRICS_ALLOW_CIDRS: refusing wildcard '${cidr}'" >&2
                exit 1
                ;;
        esac
        printf 'allow %s;\n' "$cidr" >> /tmp/gateway-metrics-allow.conf
    done
    echo "Metrics: additional CIDRs: ${METRICS_ALLOW_CIDRS}"
fi
echo 'deny all;' >> /tmp/gateway-metrics-allow.conf

exec openresty -g "daemon off;"
