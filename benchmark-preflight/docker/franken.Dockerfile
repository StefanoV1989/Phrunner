FROM dunglas/frankenphp:1.14-php8.5-trixie
RUN set -eux; if ! php -m | grep -qi '^pdo_mysql$'; then install-php-extensions pdo_mysql; fi
RUN set -eux; if ! php -m | grep -qi '^pcntl /usr/local/etc/php/conf.d/99-benchmark.ini
COPY docker/Caddyfile /etc/caddy/Caddyfile
WORKDIR /app
ENTRYPOINT []
CMD ["frankenphp","run","--config","/etc/caddy/Caddyfile","--adapter","caddyfile"]
; then install-php-extensions pcntl; fi; php -r 'if (!defined("SIGINT")) exit(1);'
COPY docker/performance.ini /usr/local/etc/php/conf.d/99-benchmark.ini
COPY docker/Caddyfile /etc/caddy/Caddyfile
WORKDIR /app
ENTRYPOINT []
CMD ["frankenphp","run","--config","/etc/caddy/Caddyfile","--adapter","caddyfile"]
