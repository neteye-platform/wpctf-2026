# syntax=docker/dockerfile:1
FROM rust:1.91-slim-bookworm@sha256:8514999d4786ef12efe89239e86b3d0a021b94b9d35108c8efe6c79ca7dc1a65 AS cli
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    --mount=type=cache,target=/build/cli-target \
    CARGO_TARGET_DIR=/build/cli-target cargo install --locked \
    --version 50.0.0 --root /out datafusion-cli
RUN strip /out/bin/datafusion-cli

FROM rust:1.91-slim-bookworm@sha256:8514999d4786ef12efe89239e86b3d0a021b94b9d35108c8efe6c79ca7dc1a65 AS build
WORKDIR /build
COPY src/Cargo.toml src/Cargo.lock ./
COPY src/app.rs ./app.rs
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    --mount=type=cache,target=/build/target \
    cargo build --locked --release --bin gateway && \
    mkdir /out && cp target/release/gateway /out/
RUN mkdir -p /rootfs/work && chmod 0750 /rootfs/work

FROM rust:1.91-slim-bookworm@sha256:8514999d4786ef12efe89239e86b3d0a021b94b9d35108c8efe6c79ca7dc1a65 AS flag
ARG FLAG=WPCTF{redacted}
# build.sh uses --no-cache to generate a fresh name on every build.
RUN mkdir /rootfs && \
    suffix="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')" && \
    printf '%s\n' "$FLAG" > "/rootfs/flag_${suffix}.txt" && \
    chmod 0400 "/rootfs/flag_${suffix}.txt"

FROM gcr.io/distroless/cc-debian12:nonroot@sha256:9dac0a79194e45a7da0158a9c6da57b217585af0786db3845d1f0ec1a0dd182f AS gateway
USER 0:0
WORKDIR /work
ENV TOKIO_WORKER_THREADS=2 \
    DATAFUSION_EXECUTION_TARGET_PARTITIONS=1
COPY --from=build /rootfs/ /
COPY --from=flag /rootfs/ /
COPY --from=build /out/gateway /gateway
COPY --from=cli /out/bin/datafusion-cli /datafusion-cli
EXPOSE 8080
ENTRYPOINT ["/gateway"]

