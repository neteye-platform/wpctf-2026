# Two-stage digest-pinned ubuntu:24.04 (glibc 2.39 in and out) per
# docs/adr/0002-binary-handout-build-time-flag.md: plain COPY of the committed
# flag.txt, no secret, no build arg, no FLAG env var.
FROM docker.io/library/ubuntu:24.04@sha256:24737cef17f4e22b1977df7d9a05e77c4e28b7da5b8911f8d8ccda136bf3573c AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev make \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY src/ src/
COPY Makefile .
RUN make

FROM docker.io/library/ubuntu:24.04@sha256:24737cef17f4e22b1977df7d9a05e77c4e28b7da5b8911f8d8ccda136bf3573c
RUN apt-get update \
    && apt-get install -y --no-install-recommends socat adduser \
    && rm -rf /var/lib/apt/lists/* \
    && adduser --system --group --no-create-home chal
WORKDIR /app
COPY --from=build /build/cellarkeeper /app/cellarkeeper
RUN chown root:root /app/cellarkeeper && chmod 0555 /app/cellarkeeper
COPY --chown=chal:chal flag.txt /app/flag.txt
RUN chmod 0400 /app/flag.txt
USER chal
EXPOSE 1337
CMD ["socat", "TCP-LISTEN:1337,fork,reuseaddr", "EXEC:/app/cellarkeeper"]
