# syntax=docker/dockerfile:1
# Runtime image: serve the challenge over TCP via socat, sandboxed.
FROM ubuntu:24.04@sha256:24737cef17f4e22b1977df7d9a05e77c4e28b7da5b8911f8d8ccda136bf3573c

ARG FLAG="WPCTF{test_flag}"

ARG GLIBC=2.39-0ubuntu8.9
ADD https://launchpad.net/ubuntu/+archive/primary/+files/libc6_${GLIBC}_amd64.deb \
    https://launchpad.net/ubuntu/+archive/primary/+files/libc-bin_${GLIBC}_amd64.deb \
    /tmp/glibc/

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       socat=1.8.0.0-4ubuntu0.1 \
       libseccomp2=2.5.5-1ubuntu3.1 \
    && dpkg -i /tmp/glibc/libc6_${GLIBC}_amd64.deb \
              /tmp/glibc/libc-bin_${GLIBC}_amd64.deb \
    && test "$(dpkg-query -W -f='${Version}' libc6)" = "$GLIBC" \
    && rm -rf /var/lib/apt/lists/* /tmp/glibc

RUN useradd -m -s /usr/sbin/nologin ctf

# the "reserved maintenance report" holds the flag; only ctf may read it
RUN mkdir -p /reports \
    && echo "${FLAG}" > /reports/maintenance_report.txt \
    && chown -R root:ctf /reports \
    && chmod 0750 /reports \
    && chmod 0640 /reports/maintenance_report.txt \
    && chown root:ctf /reports/maintenance_report.txt

COPY --chown=root:root --chmod=0755 copy_carbon /usr/local/bin/copy_carbon

EXPOSE 9999
USER ctf
WORKDIR /home/ctf

CMD ["socat", "-T", "120", "TCP-LISTEN:9999,reuseaddr,fork", "EXEC:/usr/local/bin/copy_carbon,stderr"]
