FROM ubuntu:24.04
ENV TZ=UTC
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata ca-certificates libgcc-s1 libstdc++6 libxml2 libssl3t64 libcurl4t64 libonig5 libicu74 libpq5 libzip4t64 libjpeg-turbo8 libpng16-16t64 libfreetype6 libsodium23 libsqlite3-0 zlib1g && rm -rf /var/lib/apt/lists/*
WORKDIR /app
