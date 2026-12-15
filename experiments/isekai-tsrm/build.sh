#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$root/.build-isekai-tsrm"
mkdir -p "$work"
cd "$work"
version=8.5.13
curl -fL --retry 3 "https://www.php.net/distributions/php-$version.tar.xz" -o "php-$version.tar.xz"
echo "607602acaf0c3061818e9916ec44a058e8b3d43959a83862b9cd3ec7bf5b785f  php-$version.tar.xz" | sha256sum -c -
tar -xf "php-$version.tar.xz"
cd "php-$version"
python3 "$root/experiments/isekai-tsrm/patch.py" "$PWD"
./configure --prefix="$work/php" --disable-all --enable-zts --enable-debug --enable-embed=static --disable-cgi --without-pear --enable-session
make -j"$(nproc)"
make install
pc="$work/php/bin/php-config"
"$work/php/bin/php" -n -r 'echo PHP_VERSION," ZTS=",PHP_ZTS," DEBUG=",PHP_DEBUG,PHP_EOL; if(!PHP_ZTS||!PHP_DEBUG)exit(1);'
# The installed headers define the ZTS ABI. The patched TSRM symbols exist
# only in this isolated SDK. Keep the production cache and build untouched.
cc -D_GNU_SOURCE -std=gnu11 -g -O1 $("$pc" --includes) "$root/experiments/isekai-tsrm/probe.c" \
    -L"$work/php/lib" $("$pc" --ldflags) -lphp $("$pc" --libs) -pthread \
    -o "$work/isekai-tsrm-probe"
