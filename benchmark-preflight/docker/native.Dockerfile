FROM ubuntu:24.04
ENV TZ=UTC
# The verified PHrunner binary was linked on ubuntu-24.04 against PGDG
# libpq 19. Stock Ubuntu libpq 16 lacks PQclosePrepared. Use the official
# signed PGDG archive, not an unverified copied .so or fake symbol shim.
RUN set -eux; apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl; \
    install -d -m 0755 /usr/share/postgresql-common/pgdg; \
    curl -fsSL --retry 3 https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc; \
    printf '%s\n' 'deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt noble-pgdg main' > /etc/apt/sources.list.d/pgdg.list; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata libgcc-s1 libstdc++6 libxml2 libssl3t64 libcurl4t64 libonig5 libicu74 libpq5 libzip4t64 libjpeg-turbo8 libpng16-16t64 libfreetype6 libsodium23 libsqlite3-0 zlib1g; \
    dpkg-query -W libpq5; \
    rm -rf /var/lib/apt/lists/*
WORKDIR /app
