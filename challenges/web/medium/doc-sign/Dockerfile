# syntax=docker/dockerfile:1

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS employee-directory-frontend-build
WORKDIR /app/frontend
COPY src/employee-directory/frontend/package.json src/employee-directory/frontend/package-lock.json ./
RUN npm ci
COPY src/employee-directory/frontend/ ./
RUN npm run build

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS employee-directory-backend-build
RUN apk add --no-cache python3 make g++
WORKDIR /app/backend
COPY src/employee-directory/backend/package.json src/employee-directory/backend/package-lock.json ./
RUN npm ci --legacy-peer-deps
COPY src/employee-directory/backend/ ./
RUN npm run build

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS employee-directory-db-build
RUN apk add --no-cache sqlite
ARG FLAG=WPCTF{redacted}
ENV FLAG=${FLAG}
WORKDIR /app
COPY src/employee-directory/init.sql ./
COPY src/employee-directory/backend/scripts/build-db.js ./scripts/build-db.js
RUN node scripts/build-db.js init.sql init.final.sql \
 && sqlite3 directory.db < init.final.sql \
 && rm init.final.sql

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS doc-sign-frontend-build
WORKDIR /app/frontend
COPY src/doc-sign/frontend/package.json src/doc-sign/frontend/package-lock.json ./
RUN npm ci
COPY src/doc-sign/frontend/ ./
RUN npm run build

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS doc-sign-backend-build
RUN apk add --no-cache python3 make g++
WORKDIR /app/backend
COPY src/doc-sign/backend/package.json src/doc-sign/backend/package-lock.json ./
RUN npm ci --legacy-peer-deps
COPY src/doc-sign/backend/ ./
RUN npm run build && npm prune --omit=dev --legacy-peer-deps

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS doc-sign-idp-build
WORKDIR /app/idp
COPY src/doc-sign/idp/package.json src/doc-sign/idp/package-lock.json ./
RUN npm ci
COPY src/doc-sign/idp/ ./
RUN npm run build && npm prune --omit=dev

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS doc-sign-hr-bot-build
RUN apk add --no-cache python3 make g++
WORKDIR /app/hr-bot
COPY src/doc-sign/hr-bot/package.json src/doc-sign/hr-bot/package-lock.json ./
RUN npm ci
COPY src/doc-sign/hr-bot/ ./
RUN npm run build && npm prune --omit=dev

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS certs
RUN apk add --no-cache openssl
WORKDIR /certs
ARG DOCSIGN_HOST=172.17.0.2
RUN openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
      -keyout ca-key.pem -out ca.pem -days 3650 -subj "/O=doc-sign local CA" \
      -addext "basicConstraints=critical,CA:TRUE" \
      -addext "keyUsage=critical,keyCertSign,cRLSign" \
 && printf "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:::1\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n" > ext.cnf \
 && san="DNS:localhost,DNS:challenges.wpctf.it,IP:127.0.0.1,IP:::1" \
 && if printf '%s' "$DOCSIGN_HOST" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'; then san="$san,IP:$DOCSIGN_HOST"; else san="$san,DNS:$DOCSIGN_HOST"; fi \
 && printf "subjectAltName=%s\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n" "$san" > ext-docsign.cnf \
 && for name in server employee-directory doc-sign; do \
      openssl req -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
        -keyout "$name-key.pem" -out "$name.csr" -subj "/CN=localhost" \
   && if [ "$name" = "doc-sign" ]; then extfile=ext-docsign.cnf; else extfile=ext.cnf; fi \
   && openssl x509 -req -in "$name.csr" -CA ca.pem -CAkey ca-key.pem -CAcreateserial \
        -days 825 -extfile "$extfile" -out "$name.pem"; \
    done

FROM node:26-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS runtime
RUN apk add --no-cache supervisor nginx ca-certificates \
 && addgroup -S employee-directory && adduser -S -D -H -h /app/employee-directory -s /sbin/nologin -G employee-directory employee-directory \
 && addgroup -S doc-sign && adduser -S -D -H -h /app/doc-sign -s /sbin/nologin -G doc-sign doc-sign

COPY --from=certs /certs/ca.pem /usr/local/share/ca-certificates/local-ca.crt
RUN update-ca-certificates
ENV NODE_USE_SYSTEM_CA=1

COPY --from=certs /certs/server.pem /certs/server-key.pem /app/certs/
COPY --chown=employee-directory:employee-directory --from=certs /certs/employee-directory.pem /certs/employee-directory-key.pem /app/certs/
COPY --chown=doc-sign:doc-sign --from=certs /certs/doc-sign.pem /certs/doc-sign-key.pem /app/certs/
WORKDIR /app

COPY --chown=employee-directory:employee-directory --from=employee-directory-backend-build /app/backend/dist ./employee-directory/dist
COPY --chown=employee-directory:employee-directory --from=employee-directory-backend-build /app/backend/node_modules ./employee-directory/node_modules
COPY --chown=employee-directory:employee-directory --from=employee-directory-backend-build /app/backend/package.json ./employee-directory/package.json
COPY --chown=employee-directory:employee-directory --from=employee-directory-frontend-build /app/frontend/dist ./employee-directory/public
COPY --chown=employee-directory:employee-directory --from=employee-directory-db-build /app/directory.db ./employee-directory/data/directory.db

COPY --chown=doc-sign:doc-sign --from=doc-sign-backend-build /app/backend/dist ./doc-sign/dist
COPY --chown=doc-sign:doc-sign --from=doc-sign-backend-build /app/backend/node_modules ./doc-sign/node_modules
COPY --chown=doc-sign:doc-sign --from=doc-sign-backend-build /app/backend/package.json ./doc-sign/package.json
COPY --chown=doc-sign:doc-sign --from=doc-sign-frontend-build /app/frontend/dist ./doc-sign/public
COPY --chown=doc-sign:doc-sign --from=doc-sign-idp-build /app/idp/dist ./idp/dist
COPY --chown=doc-sign:doc-sign --from=doc-sign-idp-build /app/idp/node_modules ./idp/node_modules
COPY --chown=doc-sign:doc-sign --from=doc-sign-idp-build /app/idp/package.json ./idp/package.json

RUN mkdir -p /app/doc-sign/data && chown doc-sign:doc-sign /app/doc-sign/data
COPY --chown=doc-sign:doc-sign --from=doc-sign-hr-bot-build /app/hr-bot/dist ./hr-bot/dist
COPY --chown=doc-sign:doc-sign --from=doc-sign-hr-bot-build /app/hr-bot/node_modules ./hr-bot/node_modules
COPY --chown=doc-sign:doc-sign --from=doc-sign-hr-bot-build /app/hr-bot/package.json ./hr-bot/package.json

RUN chown employee-directory:employee-directory /app/employee-directory /app/employee-directory/data \
 && chown doc-sign:doc-sign /app/doc-sign /app/idp /app/hr-bot \
 && chmod 700 /app/employee-directory /app/doc-sign /app/idp /app/hr-bot \
 && chmod 600 /app/certs/*-key.pem

COPY nginx.conf /etc/nginx/nginx.conf
COPY supervisord.conf /etc/supervisord.conf

ENV NODE_ENV=production

EXPOSE 8080

CMD ["supervisord", "-c", "/etc/supervisord.conf", "-n"]
