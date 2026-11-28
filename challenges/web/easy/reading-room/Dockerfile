FROM php:8.3-apache@sha256:e520186957084dc0a5baaea83b2ef0c20b16e78c1de31b6fdb21dc1240cce42e

LABEL org.opencontainers.image.title="wpctf2026-reading-room" \
      org.opencontainers.image.description="WPCTF 2026 challenge container"

RUN --mount=type=secret,id=flag test -s /run/secrets/flag || { echo "ERROR: --secret id=flag is required (build.sh passes flag.txt)"; exit 1; }

COPY src/portal/ /var/www/html/

COPY src/php/99-challenge.ini /usr/local/etc/php/conf.d/99-challenge.ini

COPY src/preview/ /var/www/preview/

RUN --mount=type=secret,id=flag mkdir -p /var/www/internal \
    && cat /run/secrets/flag > /var/www/internal/flag.txt \
    && echo "nightly manifest OK: reading-room mirror synced; GLASSWING volumes accounted for" > /var/www/internal/nightly-manifest.txt \
    && head -c 512 /dev/urandom | gzip -n > /var/www/internal/registry-backup-2026.sql.gz

COPY src/conf/*.conf /etc/apache2/conf.d/
RUN ln -sf /etc/apache2/conf.d/10-portal-public.conf     /etc/apache2/conf-enabled/10-portal-public.conf \
 && ln -sf /etc/apache2/conf.d/20-internal-services.conf /etc/apache2/conf-enabled/20-internal-services.conf

RUN chown -R www-data:www-data /var/www/preview /var/www/internal \
    && chmod 644 /var/www/internal/*

RUN apt-get update \
 && apt-get install -y --no-install-recommends nginx supervisor \
 && rm -rf /var/lib/apt/lists/* \
 && rm -f /etc/nginx/sites-enabled/default /etc/nginx/conf.d/default.conf \
 && rm -f /etc/apache2/mods-enabled/status.load /etc/apache2/mods-enabled/status.conf \
 && sed -i '/server_tokens/d' /etc/nginx/nginx.conf \
 && sed -i 's/^Listen 80$/Listen 127.0.0.1:8080/' /etc/apache2/ports.conf \
 && sed -i 's/<VirtualHost \*:80>/<VirtualHost 127.0.0.1:8080>/' /etc/apache2/sites-available/000-default.conf \
 && ln -sf /dev/stdout /var/log/nginx/access.log \
 && ln -sf /dev/stderr /var/log/nginx/error.log

COPY front/conf.d/ /etc/nginx/conf.d/
COPY front/fragments/ /etc/nginx/fragments/
COPY front/certs/ /etc/nginx/certs/
COPY supervisor/supervisord.conf /etc/supervisor/conf.d/supervisord.conf
RUN chmod 600 /etc/nginx/certs/*.key && chmod 644 /etc/nginx/certs/*.crt

EXPOSE 80 443
CMD ["/usr/bin/supervisord", "-c", "/etc/supervisor/conf.d/supervisord.conf"]
