FROM php:8.5.13-fpm-trixie
COPY --from=composer:2 /usr/bin/composer /usr/local/bin/composer
RUN set -eux; apt-get update; apt-get install -y --no-install-recommends nginx-light unzip git; rm -rf /var/lib/apt/lists/*; \
    if ! php -m | grep -qi '^pdo_mysql$'; then docker-php-ext-install pdo_mysql; fi; \
    if ! php -m | grep -qi '^Zend OPcache$'; then docker-php-ext-install opcache; fi
COPY docker/performance.ini /usr/local/etc/php/conf.d/99-benchmark.ini
COPY docker/fpm.conf /usr/local/etc/php-fpm.d/zzzz-benchmark.conf
COPY docker/nginx.conf /etc/nginx/nginx.conf
WORKDIR /app
CMD ["sh","-ec","php-fpm -D; exec nginx -g 'daemon off;'"]
