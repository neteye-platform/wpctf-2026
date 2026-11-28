#!/bin/sh
set -eu

if [ -z "${UPSTREAM_DNS:-}" ]; then
  UPSTREAM_DNS=$(awk '/^nameserver[[:space:]]+/ { print $2; exit }' /etc/resolv.conf)
  export UPSTREAM_DNS
fi

if [ -z "${UPSTREAM_DNS:-}" ] || [ "$UPSTREAM_DNS" = "127.0.0.1" ]; then
  export UPSTREAM_DNS=1.1.1.1
fi

printf 'nameserver 127.0.0.1\noptions timeout:2 attempts:2\n' > /etc/resolv.conf
exec "$@"
