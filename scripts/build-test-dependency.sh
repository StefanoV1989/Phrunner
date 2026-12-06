#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
sdk="$root/.build/sdk-8.4.28"
dir="$root/target/test-extensions/dependent-8.4.28"
mkdir -p "$dir"
cp tests/fixtures/saker_test_dep/{config.m4,saker_test_dep.c} "$dir/"
cd "$dir"
"$sdk/bin/phpize"
./configure --with-php-config="$sdk/bin/php-config" --enable-saker_test_dep
make -j"$(nproc)"
test -f modules/saker_test_dep.so
"$sdk/bin/php" -n -d "extension=$root/target/test-extensions/8.4.28/modules/saker_test_ext.so" -d "extension=$dir/modules/saker_test_dep.so" -r 'if (!extension_loaded("saker_test_dep") || saker_dep_version() !== PHP_VERSION) exit(1);'
