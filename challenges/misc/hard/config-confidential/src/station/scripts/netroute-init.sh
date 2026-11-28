#!/bin/sh

SUFFIX="$1"

if [ -z "$SUFFIX" ]; then
	echo "netroute-init: no route suffix given" >&2
	exit 1
fi

echo "netroute-init: invoked with $# arg(s): $*"
echo "netroute-init: applying route suffix $SUFFIX"

TERM_SUBNET="192.168.2.0/24"
TERM_GATEWAY="192.168.2.1"

if [ -x /sbin/ip ]; then
	/sbin/ip route replace "$TERM_SUBNET" via "$TERM_GATEWAY" dev "$SUFFIX" 2>/dev/null
fi

echo "netroute-init: route table $SUFFIX -> $TERM_SUBNET via $TERM_GATEWAY"
echo "netroute-init: done"
exit 0
