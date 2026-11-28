FROM python:3.11-slim@sha256:07d4824036af339fa1b6ef769cc99d9c10a141769538b52b3b597c84f7a7b535

RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx supervisor \
    && rm -rf /var/lib/apt/lists/*

ARG FLAG="WPCTF{test-flag}"
ARG FLASK_SESSION_KEY="wpctf-local-session"

ENV FLAG=${FLAG}
ENV FLASK_SESSION_KEY=${FLASK_SESSION_KEY}

WORKDIR /app

COPY challenge/. .
COPY supervisord.conf /app/supervisord.conf
COPY nginx.conf /app/nginx.conf
RUN pip install -r requirements.txt

RUN mkdir -p /data \
    && cp /app/nginx.conf /etc/nginx/nginx.conf

EXPOSE 8080

CMD ["supervisord", "-c", "/app/supervisord.conf"]
