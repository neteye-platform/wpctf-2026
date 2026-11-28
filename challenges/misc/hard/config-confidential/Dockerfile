FROM python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90

RUN apt-get update \
 && apt-get install -y --no-install-recommends openssl \
 && rm -rf /var/lib/apt/lists/*

RUN groupadd -r station \
 && useradd -r -g station -s /usr/sbin/nologin -d /nonexistent www \
 && groupadd -r netroute \
 && useradd -r -g netroute -s /usr/sbin/nologin -d /nonexistent netroute

RUN mkdir -p /etc/station/tls /var/log/station /srv/www/tmp \
             /usr/libexec/station /run/station /opt/station

COPY src/ /opt/station/src/
COPY build/ /opt/station/build/
COPY rootfs/etc/station/ /etc/station/
COPY src/station/scripts/netroute-init.sh /usr/libexec/station/netroute-init.sh
COPY entrypoint.sh /usr/local/bin/entrypoint.sh

ARG CORPUS_SEED=20260811
RUN CORPUS_SEED="$CORPUS_SEED" \
        python /opt/station/build/gen_corpus.py /var/log/station \
 && python -m compileall -q -b /opt/station/src \
 && find /opt/station/src -name '*.py' -delete \
 && find /opt/station/src -name '__pycache__' -type d -exec rm -rf {} + \
 && rm -rf /opt/station/build

RUN chmod 0755 /usr/libexec/station/netroute-init.sh /usr/local/bin/entrypoint.sh \
 && chown root:station /var/log/station /srv/www/tmp /run/station \
 && chmod 0775 /var/log/station /srv/www/tmp \
 && chmod 0770 /run/station \
 && chown www:station /var/log/station/access.log \
 && chmod 0644 /var/log/station/*.log /var/log/station/*.gz /var/log/station/flag.txt

ARG FLAG=WPCTF{redacted}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STATION_SRC=/opt/station/src \
    AGENT_SOCKET=/run/station/agent.sock \
    LOG_DIR=/var/log/station \
    WWW_ROOT=/srv/www \
    STATION_LOG=/var/log/station/station.log \
    NETROUTE_SCRIPT=/usr/libexec/station/netroute-init.sh \
    OPS_LOG=/var/log/station-agent.log \
    OPS_ACCESS_LOG=/var/log/station-access.log \
    TLS_CERT=/etc/station/tls/server.crt \
    TLS_KEY=/etc/station/tls/server.key \
    HTTPS_PORT=8443 \
    HTTP_PORT=8080 \
    VISITOR_PASSWORD="Sr7-Field.Access!24" \
    FLAG=${FLAG}

EXPOSE 8443

HEALTHCHECK --interval=10s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import socket; socket.create_connection(('127.0.0.1',8443),3).close()"

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
