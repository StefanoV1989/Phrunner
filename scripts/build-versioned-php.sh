#!/usr/bin/env bash
# Experimental parallel SDK builds. Exact source versions are allowlisted.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
version="${1:-}"
case "$version" in
  8.5.13) exec bash scripts/build-php.sh ;;
  8.4.28) digest=0c8ec360e5dd8154f270b2fd50cd44ecc824e6ee39c85f911312b80d4daecd72 ;;
  *) echo "Unsupported SDK version: $version" >&2; exit 2 ;;
esac
prefix="$root/.build/sdk-$version"
work="$root/.build/source-$version"
if [[ -f "$prefix/lib/libphp.a" && -x "$prefix/bin/php-config" && -x "$prefix/bin/php" ]]; then
  [[ "$("$prefix/bin/php-config" --version)" == "$version" ]]
  "$prefix/bin/php" -n -r 'exit(PHP_ZTS ? 0 : 1);'
  exit 0
fi
mkdir -p "$work"
cd "$work"
curl -fL --retry 3 "https://www.php.net/distributions/php-$version.tar.xz" -o "php-$version.tar.xz"
echo "$digest  php-$version.tar.xz" | sha256sum -c -
tar -xf "php-$version.tar.xz"
cd "php-$version"
./configure --prefix="$prefix" --enable-zts --enable-embed=static --disable-cgi --without-pear \
  --with-config-file-path="$prefix/etc" --with-config-file-scan-dir="$prefix/etc/conf.d" \
  --with-openssl --with-curl --with-zlib --enable-mbstring --enable-bcmath --enable-intl \
  --with-mysqli=mysqlnd --with-pdo-mysql=mysqlnd --with-pdo-pgsql --with-pgsql \
  --with-zip --enable-gd --with-jpeg --with-freetype --with-sodium --enable-exif --enable-sockets
make -j"$(nproc)"
make install
test -f "$prefix/lib/libphp.a"
[[ "$("$prefix/bin/php-config" --version)" == "$version" ]]
"$prefix/bin/php" -n -r 'echo PHP_VERSION, " ZTS=", PHP_ZTS, PHP_EOL; if (!PHP_ZTS) exit(1);'
