#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/build-php.sh
export PHP_CONFIG="$PWD/.build/php/bin/php-config"
cargo build --release
ldd target/release/phrunner
mkdir -p dist/phrunner-linux-x86_64
cp target/release/phrunner php.ini phrunner.toml README.md ROADMAP.md dist/phrunner-linux-x86_64/
# Public executable name; same native binary, no wrapper or extra process.
ln -sfn phrunner dist/phrunner-linux-x86_64/saker
cp -r applications extensions docs deployment compat examples dist/phrunner-linux-x86_64/
mkdir -p dist/phrunner-linux-x86_64/licenses
cp .build/php-8.5.13/LICENSE dist/phrunner-linux-x86_64/licenses/PHP-LICENSE
cp LICENSE dist/phrunner-linux-x86_64/licenses/PHrunner-LICENSE
# Record dynamic system dependencies; only Zend/PHP itself is statically linked.
ldd target/release/phrunner > dist/phrunner-linux-x86_64/system-libraries.txt
tar -C dist -czf dist/phrunner-linux-x86_64.tar.gz phrunner-linux-x86_64
(cd dist && sha256sum phrunner-linux-x86_64.tar.gz > phrunner-linux-x86_64.tar.gz.sha256)
