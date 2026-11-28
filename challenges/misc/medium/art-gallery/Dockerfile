# Build stage: compile the API server.
FROM debian:trixie-slim@sha256:a72b4433de1cf7d6bae0c4cee74d0547f58601a643b3375f070c51600d63b6b2 AS build

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc make libc6-dev libpng-dev zlib1g-dev libcivetweb-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
COPY challenge/Makefile challenge/*.c challenge/*.h ./
RUN make server


# Runtime stage: nginx serves the website and proxies /api/ to the server, under supervisor.
FROM debian:trixie-slim@sha256:a72b4433de1cf7d6bae0c4cee74d0547f58601a643b3375f070c51600d63b6b2

ARG FLAG="WPCTF{test-flag}"
ENV FLAG=${FLAG}

RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx supervisor python3 libpng16-16t64 libcivetweb1 \
    && rm -rf /var/lib/apt/lists/*

# The API runs unprivileged, nginx workers run as www-data.
RUN useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin gallery
RUN install -d -o gallery -g gallery /run/art-gallery

COPY --from=build /src/target/server /app/server
COPY challenge/www /app/www
COPY bot.py /app/bot.py
COPY supervisord.conf /app/supervisord.conf
COPY nginx.conf /etc/nginx/nginx.conf
RUN chmod -R a+rX /app

EXPOSE 8080

CMD ["supervisord", "-c", "/app/supervisord.conf"]
