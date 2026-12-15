#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$root/.build-isekai-tsrm"
mode="${1:-minimal-debug}"
case "$mode" in minimal-debug|full-release) ;; *) exit 2 ;; esac
mkdir -p "$work"
cd "$work"
version=8.5.13
if [[ "${ISEKAI_SDK_CACHE_HIT:-0}" != 1 ]]; then
curl -fL --retry 3 "https://www.php.net/distributions/php-$version.tar.xz" -o "php-$version.tar.xz"
echo "607602acaf0c3061818e9916ec44a058e8b3d43959a83862b9cd3ec7bf5b785f  php-$version.tar.xz" | sha256sum -c -
tar -xf "php-$version.tar.xz"
cd "php-$version"
python3 "$root/experiments/isekai-tsrm/patch.py" "$PWD"
# The main runtime gate uses its standard mysqlnd hook patch as well.
if [[ "$mode" == full-release ]]; then
  python3 "$root/scripts/patch-mysqlnd-handle.py" "$PWD"
fi
common=(--prefix="$work/php" --enable-zts --enable-embed=static --disable-cgi --without-pear)
if [[ "$mode" == minimal-debug ]]; then
  ./configure "${common[@]}" --disable-all --enable-debug --enable-session
else
  ./configure "${common[@]}" \
    --with-openssl --with-curl --with-zlib --enable-mbstring --enable-bcmath --enable-intl \
    --with-mysqli=mysqlnd --with-pdo-mysql=mysqlnd --with-pdo-pgsql --with-pgsql \
    --with-zip --enable-gd --with-jpeg --with-freetype --with-sodium --enable-exif --enable-sockets
fi
make -j"$(nproc)"
make install
else
  test -x "$work/php/bin/php-config"
  test -f "$work/php/lib/libphp.a"
  echo "ISEKAI_SDK_CACHE_REUSED mode=$mode"
fi
pc="$work/php/bin/php-config"
"$work/php/bin/php" -n -r 'echo PHP_VERSION," ZTS=",PHP_ZTS," DEBUG=",PHP_DEBUG,PHP_EOL; if(!PHP_ZTS || (bool)PHP_DEBUG !== ($argv[1]==="minimal-debug")){fwrite(STDERR,"Unexpected SDK mode\n");exit(1);}' "$mode"
"$work/php/bin/php" -n -m
# The installed headers define the ZTS ABI. The patched TSRM symbols exist
# only in this isolated SDK. Keep the production cache and build untouched.
cc -D_GNU_SOURCE -std=gnu11 -g -O1 $("$pc" --includes) "$root/experiments/isekai-tsrm/probe.c" \
    -L"$work/php/lib" $("$pc" --ldflags) -lphp $("$pc" --libs) -pthread \
    -o "$work/isekai-tsrm-probe"

test -x "$work/isekai-tsrm-probe"
# Historical green pair fixture, compiled against the same new SDK.
cc -D_GNU_SOURCE -std=gnu11 -g -O1 $("$pc" --includes) "$root/experiments/isekai-tsrm/probe-legacy.c" \
    -L"$work/php/lib" $("$pc" --ldflags) -lphp $("$pc" --libs) -pthread \
    -o "$work/isekai-tsrm-legacy"
test -x "$work/isekai-tsrm-legacy"
# Separate loopback SAPI server; original probes remain unchanged.
cc -D_GNU_SOURCE -std=gnu11 -g -O1 $("$pc" --includes) "$root/experiments/isekai-tsrm/http-probe.c" \
    -L"$work/php/lib" $("$pc" --ldflags) -lphp $("$pc" --libs) -pthread \
    -o "$work/isekai-http-probe"
test -x "$work/isekai-http-probe"
# Compile separate Rust/Tokio broker and same C HTTP path with Tokio completion.
manifest="$root/experiments/isekai-tsrm/tokio/Cargo.toml"
CARGO_TARGET_DIR="$work/tokio-target" cargo test --manifest-path "$manifest" --release
CARGO_TARGET_DIR="$work/tokio-target" cargo build --manifest-path "$manifest" --release
cc -D_GNU_SOURCE -DISEKAI_TOKIO -std=gnu11 -g -O1 $("$pc" --includes) "$root/experiments/isekai-tsrm/http-probe.c" \
    -L"$work/php/lib" $("$pc" --ldflags) -lphp $("$pc" --libs) \
    "$work/tokio-target/release/libisekai_fixed32_readiness.a" -pthread -ldl -lm -lrt -lutil \
    -o "$work/isekai-http-tokio-probe"
test -x "$work/isekai-http-tokio-probe"
# The standalone Axum ingress uses the same patched SDK, not production bridge.
PHP_CONFIG="$pc" CARGO_TARGET_DIR="$work/tokio-target" cargo build --manifest-path "$root/experiments/isekai-tsrm/router/Cargo.toml" --release
test -x "$work/tokio-target/release/isekai-router-probe"
echo "SAKER_TSRM_PROBE_BUILD_OK mode=$mode"
