#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Separate crate: no libphp, php-config, PHP SDK or PHP build script.
env -u PHP_CONFIG cargo build --release --manifest-path master/Cargo.toml --target-dir target/master
ldd target/master/release/phrunner-master
mkdir -p dist/phrunner-master-linux-x86_64
cp target/master/release/phrunner-master LICENSE dist/phrunner-master-linux-x86_64/
# Public management executable alias; internal Cargo name retained for CI.
ln -sfn phrunner-master dist/phrunner-master-linux-x86_64/saker-master
tar -C dist -czf dist/phrunner-master-linux-x86_64.tar.gz phrunner-master-linux-x86_64
(cd dist && sha256sum phrunner-master-linux-x86_64.tar.gz > phrunner-master-linux-x86_64.tar.gz.sha256)
