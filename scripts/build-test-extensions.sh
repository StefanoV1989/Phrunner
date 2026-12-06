#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
for version in 8.5.13 8.4.28; do
  if [[ "$version" == 8.5.13 ]]; then sdk="$root/.build/php"; else sdk="$root/.build/sdk-$version"; fi
  dir="$root/target/test-extensions/$version"
  mkdir -p "$dir"
  cp tests/fixtures/saker_test_ext/{config.m4,saker_test_ext.c} "$dir/"
  (
    cd "$dir"
    "$sdk/bin/phpize"
    ./configure --with-php-config="$sdk/bin/php-config" --enable-saker_test_ext
    make -j"$(nproc)"
    test -f modules/saker_test_ext.so
    "$sdk/bin/php" -n -d "extension=$dir/modules/saker_test_ext.so" -r 'if (!extension_loaded("saker_test_ext") || saker_test_version() !== PHP_VERSION) exit(1);'
  )
done
