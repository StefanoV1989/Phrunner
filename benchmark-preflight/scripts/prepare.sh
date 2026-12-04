#!/usr/bin/env bash
set -euo pipefail
mkdir -p results .cache
# Validate local source syntax before image builds (runner includes PHP).
for f in php/*.php; do php -l "$f"; done
python3 -m py_compile scripts/compare.py
bash -n scripts/get-phrunner.sh
bash scripts/get-phrunner.sh
unset GH_TOKEN
# Immutable files for every PHP arm; edit only the verified disposable ini.
sed -i 's/^opcache.validate_timestamps=.*/opcache.validate_timestamps=0/' phrunner-bin/php.ini
sha256sum phrunner-bin/php.ini > results/phrunner-test-ini-sha256.txt
grep -qx 'opcache.validate_timestamps=0' phrunner-bin/php.ini
docker build -t bench-native -f docker/native.Dockerfile .
# Resolve ALL relocations, not just DT_NEEDED library filenames. Fail before
# Composer/Rust builds if the pinned executable cannot load in this image.
docker run --rm -v "$PWD/phrunner-bin:/opt/phrunner:ro" bench-native ldd -r /opt/phrunner/phrunner > results/phrunner-ldd.txt 2>&1
! grep -Ei 'not found|undefined symbol|version .* not found' results/phrunner-ldd.txt
docker run --rm -e LD_BIND_NOW=1 -v "$PWD/phrunner-bin:/opt/phrunner:ro" bench-native /opt/phrunner/phrunner --help | tee results/phrunner-loader.txt
docker run --rm bench-native dpkg-query -W libpq5 libssl3t64 libc6 | tee results/native-libraries.txt
docker build -t bench-fpm -f docker/fpm.Dockerfile .
docker build -t bench-franken -f docker/franken.Dockerfile .
docker pull mysql:8.4.13
for image in bench-fpm bench-franken bench-native mysql:8.4.13; do
  docker image inspect "$image" --format '{{.Id}} {{json .RepoDigests}}'
done > results/images.txt
# Create exactly one Laravel app, use it for all PHP arms.
mkdir -p app .cache/composer
runphp() { docker run --rm --network host --user "$(id -u):$(id -g)" -e HOME=/tmp -e COMPOSER_HOME=/composer -v "$PWD/.cache/composer:/composer" -v "$PWD/app:/app" -w /app bench-fpm "$@"; }
if [[ ! -f app/composer.json ]]; then
  runphp composer create-project laravel/laravel /app '^12.0' --no-dev --prefer-dist --no-interaction --no-scripts
fi
mkdir -p app/app/Http/Middleware
cp php/bootstrap.php app/bootstrap/app.php
cp php/api.php app/routes/api.php
cp php/BenchUser.php php/BenchType.php php/BenchRole.php app/app/Models/
cp php/BenchPass.php app/app/Http/Middleware/
cat > app/.env <<'ENV'
APP_NAME=Benchmark
APP_ENV=production
APP_KEY=base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
APP_DEBUG=false
APP_URL=http://127.0.0.1:18080
LOG_CHANNEL=stderr
LOG_LEVEL=error
DB_CONNECTION=mysql
DB_HOST=127.0.0.1
DB_PORT=13306
DB_DATABASE=bench
DB_USERNAME=bench
DB_PASSWORD=bench-ci-only
DB_CHARSET=utf8mb4
DB_COLLATION=utf8mb4_general_ci
SESSION_DRIVER=array
CACHE_STORE=array
QUEUE_CONNECTION=sync
ENV
runphp composer install --no-dev --prefer-dist --no-interaction --optimize-autoloader --no-scripts --classmap-authoritative
runphp php artisan package:discover --ansi
runphp php artisan config:cache
runphp php artisan route:cache
runphp php artisan --version | tee results/laravel-version.txt
chmod -R a+rwX app/storage app/bootstrap/cache
cp app/composer.lock results/composer.lock
# Separate copy: ordinary Laravel remains free of the additional Octane provider.
cp -a app app-octane
runcomposer_octane() { docker run --rm --network host --user "$(id -u):$(id -g)" -e HOME=/tmp -e COMPOSER_HOME=/composer -v "$PWD/.cache/composer:/composer" -v "$PWD/app-octane:/app" -w /app bench-fpm "$@"; }
runcomposer_octane composer require 'laravel/octane:^2.0' --update-no-dev --prefer-dist --no-interaction --no-scripts --optimize-autoloader
runoctane() { docker run --rm --network host --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD/app-octane:/app" -w /app bench-franken "$@"; }
# Use the already installed FrankenPHP from the same image, not a downloaded binary.
runoctane sh -ec 'command -v frankenphp; frankenphp version; php artisan optimize:clear; php artisan package:discover; php artisan octane:install --server=frankenphp --no-interaction; test -f public/frankenphp-worker.php; test ! -e frankenphp; php artisan config:cache; php artisan route:cache; php artisan octane:start --help' > results/octane-setup.txt 2>&1 || { cat results/octane-setup.txt; exit 1; }
chmod -R a+rwX app-octane/storage app-octane/bootstrap/cache
cp app-octane/composer.lock results/octane-composer.lock
# Exactly the same Octane app and dependencies for both persistent servers.
cp php/phrunner.php app-octane/bootstrap/phrunner.php
printf 'initial\n' > app-octane/.phrunner-generation
python3 - <<'PYLOCK'
import json
from pathlib import Path
base={p['name']:p['version'] for p in json.loads(Path('app/composer.lock').read_text())['packages']}
oct={p['name']:p['version'] for p in json.loads(Path('app-octane/composer.lock').read_text())['packages']}
changed={k:[v,oct.get(k)] for k,v in base.items() if oct.get(k)!=v}
assert not changed,('Octane changed baseline dependencies',changed)
print('OCTANE_SHARED_DEPENDENCIES_MATCH',oct['laravel/octane'])
PYLOCK
cp -r docker results/runtime-config
docker run --rm bench-fpm php -v > results/php-fpm-version.txt
docker run --rm bench-franken php -v > results/franken-php-version.txt
docker run --rm bench-franken frankenphp version > results/franken-version.txt
# Rust upstream pinned; checkout performed by workflow before this script.
cp rust/app.rs rust/benchmark.rs laravel-rust/src/
cp rust/database.rs laravel-rust/src/config/database.rs
python3 - <<'PY'
from pathlib import Path
p=Path('laravel-rust/Cargo.toml')
s=p.read_text()
old='laravel-rust = { version = "0.1", features = ["database-postgres", "redis", "sqs"] }'
assert old in s
p.write_text(s.replace(old,'laravel-rust = { version = "=0.1.4", features = ["database-mysql", "redis", "sqs"] }'))
PY
rm -f laravel-rust/.cargo/config.toml
rustup toolchain install 1.99.0 --profile minimal
(cd laravel-rust && cargo +1.99.0 build --release && cargo +1.99.0 tree -p laravel-rust --depth 1) | tee results/rust-build.txt
cp laravel-rust/Cargo.lock results/Cargo.lock
git -C laravel-rust rev-parse HEAD > results/rust-source.txt
sha256sum laravel-rust/target/release/laravel-rust-skeleton > results/rust-sha256.txt
docker run --rm -v "$PWD/laravel-rust:/app:ro" bench-native ldd -r /app/target/release/laravel-rust-skeleton > results/rust-ldd.txt 2>&1
! grep -Ei 'not found|undefined symbol|version .* not found' results/rust-ldd.txt
# The disposable DB lives in a same two logical CPUs as all runtime arms and load generator.
docker run -d --name bench-db --network host --cpuset-cpus=0,1,2,3 --memory=2g -e MYSQL_ROOT_PASSWORD=bench-root-only -e MYSQL_DATABASE=bench -e MYSQL_USER=bench -e MYSQL_PASSWORD=bench-ci-only mysql:8.4.13 --bind-address=127.0.0.1 --port=13306 --max-connections=128 --character-set-server=utf8mb4 --collation-server=utf8mb4_general_ci --mysqlx=OFF
ready=0
for _ in $(seq 1 90); do
  if docker exec bench-db mysql -h127.0.0.1 -P13306 -ubench -pbench-ci-only bench -N -e 'SELECT 1' 2>/dev/null | grep -qx 1; then ready=1; break; fi
  sleep 1
done
test "$ready" = 1
docker exec -i bench-db mysql -uroot -pbench-root-only bench < fixtures/seed.sql
docker exec bench-db mysql -uroot -pbench-root-only bench -e 'SELECT VERSION(); SELECT COUNT(*) FROM users; SELECT COUNT(*) FROM users_roles;' > results/mysql.txt
