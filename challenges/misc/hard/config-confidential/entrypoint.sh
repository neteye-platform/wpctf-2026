#!/bin/sh
set -eu

: "${STATION_SRC:=/opt/station/src}"
: "${AGENT_SOCKET:=/run/station/agent.sock}"
: "${TLS_CERT:=/etc/station/tls/server.crt}"
: "${TLS_KEY:=/etc/station/tls/server.key}"

printf '%s\n' "${FLAG:-WPCTF{redacted\}}" > /etc/station/flag
chown root:netroute /etc/station/flag
chmod 0440 /etc/station/flag

: "${OPS_LOG:=/var/log/station-agent.log}"
: "${OPS_ACCESS_LOG:=/var/log/station-access.log}"
touch "$OPS_LOG" "$OPS_ACCESS_LOG"
chown root:root "$OPS_LOG"
chown www:station "$OPS_ACCESS_LOG"
chmod 0640 "$OPS_LOG" "$OPS_ACCESS_LOG"

if [ ! -f "$TLS_CERT" ] || [ ! -f "$TLS_KEY" ]; then
	openssl req -x509 -newkey rsa:2048 -sha256 -days 3650 -nodes \
		-keyout "$TLS_KEY" -out "$TLS_CERT" \
		-subj "/C=IT/ST=South Tyrol/L=Bolzano/O=alpitronic/CN=CTF" \
		-addext "subjectAltName=DNS:CTF,DNS:localhost,IP:127.0.0.1" \
		>/dev/null 2>&1
	chgrp station "$TLS_KEY"
	chmod 0640 "$TLS_KEY"
	chmod 0644 "$TLS_CERT"
fi

(
	while :; do
		python "$STATION_SRC/station/sysagentd.pyc" || true
		sleep 1
	done
) &

i=0
while [ ! -S "$AGENT_SOCKET" ] && [ "$i" -lt 100 ]; do
	sleep 0.1
	i=$((i + 1))
done
if [ ! -S "$AGENT_SOCKET" ]; then
	echo "entrypoint: privilege broker did not come up" >&2
	exit 1
fi

exec python "$STATION_SRC/station/webd.pyc"
