#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
version=8.5.13
prefix="$root/.build/php-nts"
if [[ -x "$prefix/sbin/php-fpm" && -x "$prefix/bin/php" ]]; then
  "$prefix/bin/php" -n -r 'if (PHP_VERSION !== "8.5.13" || PHP_ZTS || !extension_loaded("pcntl")) exit(1);'
  exit 0
fi
mkdir -p .build
tarball="$root/.build/php-$version.tar.xz"
if [[ ! -f "$tarball" ]]; then
  curl -fL --retry 3 "https://www.php.net/distributions/php-$version.tar.xz" -o "$tarball"
fi
echo "607602acaf0c3061818e9916ec44a058e8b3d43959a83862b9cd3ec7bf5b785f  $tarball" | sha256sum -c -
tmp=$(mktemp -d "$root/.build/nts-src.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
tar -xf "$tarball" -C "$tmp"
cd "$tmp/php-$version"
# Same extensions and compiler defaults as embed build; NTS for conventional FPM/CLI.
./configure --prefix="$prefix" --disable-zts --enable-fpm --enable-pcntl --disable-cgi --without-pear \
  --with-config-file-path="$prefix/etc" --with-config-file-scan-dir="$prefix/etc/conf.d" \
  --with-openssl --with-curl --with-zlib --enable-mbstring --enable-bcmath --enable-intl \
  --with-mysqli=mysqlnd --with-pdo-mysql=mysqlnd --with-pdo-pgsql --with-pgsql \
  --with-zip --enable-gd --with-jpeg --with-freetype --with-sodium --enable-exif --enable-sockets
make -j"$(nproc)"
make install
"$prefix/bin/php" -n -r 'echo PHP_VERSION, " ZTS=", PHP_ZTS, PHP_EOL; if (PHP_VERSION !== "8.5.13" || PHP_ZTS || !extension_loaded("pcntl")) exit(1);'
