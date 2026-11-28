FROM python:3.14-slim@sha256:f85c5697265c178cc6887276c55fe16cf3d14ca35c3df6a5eab3b360534a55d2 AS generator

WORKDIR /build

COPY generator/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY generator/generate_model.py .
# the flag is only mounted for this step, it is never written to a layer
RUN --mount=type=secret,id=flag,required=true \
    python3 generate_model.py --flag-file /run/secrets/flag --out /build/model.keras


# self-signed certificate for the API, generated at build time
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS certs
RUN apk add --no-cache openssl
WORKDIR /certs
RUN openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
      -keyout key.pem -out cert.pem -days 3650 -subj "/CN=localhost" \
      -addext "subjectAltName=DNS:localhost,DNS:challenges.wpctf.it,IP:127.0.0.1,IP:::1"


FROM python:3.14-slim@sha256:f85c5697265c178cc6887276c55fe16cf3d14ca35c3df6a5eab3b360534a55d2

RUN useradd --system --no-create-home --shell /usr/sbin/nologin chal

WORKDIR /app

COPY challenge/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY challenge/app.py challenge/svm_pin.py ./
COPY --from=generator /build/model.keras ./assets/model.keras
COPY --from=certs --chown=chal:nogroup /certs/cert.pem /certs/key.pem ./certs/
RUN chmod 400 certs/key.pem
RUN chmod -R a-w /app

USER chal

EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", \
     "--ssl-certfile", "certs/cert.pem", "--ssl-keyfile", "certs/key.pem"]
