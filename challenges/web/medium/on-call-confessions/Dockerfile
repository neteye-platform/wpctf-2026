FROM golang:1.21.2@sha256:e9ebfe932adeff65af5338236f0b0604c86b143c1bff3e1d0551d8f6196ab5c5 AS gateway-builder
WORKDIR /src
COPY src/gateway/go.mod ./
COPY src/gateway/main.go ./
RUN CGO_ENABLED=0 GOOS=linux go build -o /build/gateway

FROM node:20-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl supervisor \
    && rm -rf /var/lib/apt/lists/*

ARG FLAG="WPCTF{redacted}"

WORKDIR /app

# Backend (single Node.js process) + GUI
COPY src/backend/server.js /app/backend/server.js
COPY src/backend/web /app/backend/web

COPY src/conf/supervisord.conf /etc/supervisor/conf.d/supervisord.conf
COPY --from=gateway-builder /build/gateway /app/gateway

RUN printf '%s' "${FLAG}" > /app/flag.txt \
    && chmod +x /app/gateway

EXPOSE 8080

CMD ["/usr/bin/supervisord","-n","-c","/etc/supervisor/conf.d/supervisord.conf"]
