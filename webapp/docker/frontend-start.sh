#!/bin/sh
# Generate runtime config, then run nginx as the unprivileged image user.
set -eu

/docker-entrypoint.d/40-runtime-config.sh

exec nginx -g 'daemon off;'
