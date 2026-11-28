# syntax=docker/dockerfile:1.6
# =============================================================================
# QuackRates CTF — single-container challenge image (ADR-0004 topology)
#
# Build context MUST be src/ :
#   podman build -t quackrates-ctf src
# (run from the repository root; all COPY paths below are src/-relative)
#
# Base: Playwright Python on Ubuntu 24.04 'noble' — pinned because the
# Playwright python package must match the baked chromium build, and noble is
# the newest LTS whose *main* archive ships PostgreSQL 16 (the contract's
# pinned major). Debian bookworm would only offer PG15.
#
# Stack (all inside this one container, orchestrated by supervisord via
# entrypoint.sh):
#   postgresql-16 · Keycloak 26.8.0 (dist tarball + kc.sh, needs a JRE)
#   · caddy (official Cloudsmith apt repo) · 3 python services in /opt/venv
# =============================================================================
FROM mcr.microsoft.com/playwright/python:v1.50.0-noble@sha256:706130e55f22d2c81e272e0bf987be194bbbca232ab554b440f3116e74b00b60

ARG KEYCLOAK_VERSION=26.8.0
ARG PLAYWRIGHT_VERSION=1.50.0
ARG CADDY_VERSION=2.11.7

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# --- Base tooling + PostgreSQL 16 + supervisor + JRE for Keycloak -----------
# openjdk-21-jre-headless: Keycloak 26 runs on Java 17+; 21 is noble's LTS JRE.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl openssl xz-utils gnupg \
      python3.12-venv \
      postgresql-16 postgresql-client-16 \
      supervisor \
      openjdk-21-jre-headless \
      procps iproute2 \
 && rm -rf /var/lib/apt/lists/*

# --- Caddy (pinned official release binary; served via supervisord) ---------
# Installed as a version-pinned static binary (same approach as Keycloak) for
# reproducible TLS behavior; /usr/bin/caddy matches the supervisord command.
RUN curl -fsSL -o /tmp/caddy.tar.gz \
      "https://github.com/caddyserver/caddy/releases/download/v${CADDY_VERSION}/caddy_${CADDY_VERSION}_linux_amd64.tar.gz" \
 && tar -xzf /tmp/caddy.tar.gz -C /usr/bin caddy \
 && rm /tmp/caddy.tar.gz \
 && chmod +x /usr/bin/caddy \
 && caddy version

# --- Keycloak 26.8.0 server distribution (pinned in ADR-0003) ---------------
# URL verified against the GitHub release assets for tag 26.8.0
# (keycloak-26.8.0.tar.gz). Build-time `kc.sh build` primes the dist; runtime
# adds flags via `start --optimized=false` (see supervisord.conf).
RUN curl -fsSL -o /tmp/keycloak.tar.gz \
      "https://github.com/keycloak/keycloak/releases/download/${KEYCLOAK_VERSION}/keycloak-${KEYCLOAK_VERSION}.tar.gz" \
 && tar -xzf /tmp/keycloak.tar.gz -C /opt \
 && mv "/opt/keycloak-${KEYCLOAK_VERSION}" /opt/keycloak \
 && rm /tmp/keycloak.tar.gz \
 && /opt/keycloak/bin/kc.sh build

# --- Python venv for the three challenge services ----------------------------
# The base image ships Ubuntu's externally-managed python; use a venv and pin
# playwright to the version matching the image's browsers (/ms-playwright).
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"
RUN pip install "playwright==${PLAYWRIGHT_VERSION}"

# --- Foundation files (this phase) -------------------------------------------
COPY db/              /opt/challenge/db/
COPY keycloak/        /opt/challenge/keycloak/
COPY caddy/           /opt/challenge/caddy/
COPY supervisord.conf /opt/challenge/supervisord.conf
COPY entrypoint.sh    /opt/challenge/entrypoint.sh
# flag.jpg is PRE-RENDERED by the build harness and staged into the build
# context (real flag for the backend image, decoy for the player dist/zip).
# The render tool + template live in assets/ and never enter any image.
# See build.sh (build_docker overlays the real flag) and scripts/make_dist.py.
COPY flag.jpg         /opt/challenge/state/flag.jpg

# --- Service skeletons (application code lands in later phases) --------------
# Each lane drops its implementation + a REAL requirements.txt into its dir and
# rebuilds; the loop below picks it up automatically.
COPY ledger/          /opt/challenge/ledger/
COPY resource_server/ /opt/challenge/resource_server/
COPY quackrates/      /opt/challenge/quackrates/
COPY tests/           /opt/challenge/tests/

RUN set -eux; \
    for svc in ledger resource_server quackrates; do \
      req="/opt/challenge/${svc}/requirements.txt"; \
      if [ -s "$req" ]; then \
        pip install -r "$req"; \
      else \
        echo "TODO(later phase): ${svc}/requirements.txt is still the empty stub - install ${svc}'s deps in its implementation phase"; \
      fi; \
    done

# --- Runtime layout -----------------------------------------------------------
# /opt/challenge/secrets  -> quackrates_bootstrap.json (written each boot)
# /opt/challenge/state    -> persisted generated secrets, Caddy CA, key material handoff
RUN mkdir -p /opt/challenge/secrets /opt/challenge/state /opt/challenge/bin /var/lib/caddy \
 && chmod +x /opt/challenge/entrypoint.sh

# --- Unprivileged per-service users (privilege separation) -------------------
# Each HTTP/browser service drops to its own uid at runtime (supervisord user=);
# state secrets are chowned to their single consumer in entrypoint.sh after
# provisioning. caddy (needs :443) and keycloak stay root; postgres drops to
# the postgres account already.
RUN useradd -u 10001 -m -d /home/ledgeruser -s /usr/sbin/nologin ledgeruser \
 && useradd -u 10002 -m -d /home/rsuser    -s /usr/sbin/nologin rsuser \
 && useradd -u 10003 -m -d /home/deskuser  -s /usr/sbin/nologin deskuser \
 && useradd -u 10004 -m -d /home/backenduser -s /usr/sbin/nologin backenduser

EXPOSE 443

ENTRYPOINT ["/opt/challenge/entrypoint.sh"]
