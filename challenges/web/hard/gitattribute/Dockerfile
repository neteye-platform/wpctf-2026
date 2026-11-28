FROM node:24-alpine3.23@sha256:3946fb783fdce8a2812136ea694bc95c698c4f4096f3fd18568dc27a8ac389dc

ARG FLAG=WPCTF{redacted}

RUN apk add --no-cache git gnupg=2.4.9-r0

WORKDIR /app
COPY src/package*.json ./
RUN npm ci --omit=dev

COPY src/app.js ./app.js
COPY src/entrypoint.sh /entrypoint.sh

RUN printf '%s\n' "$FLAG" > /flag.txt \
    && chmod 0400 /flag.txt \
    && chmod 0755 /entrypoint.sh

EXPOSE 3000

ENTRYPOINT ["/entrypoint.sh"]
CMD ["node", "--insecure-http-parser", "app.js"]
