#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/build-php.sh
export PHP_CONFIG="$PWD/.build/php/bin/php-config"
cargo build --release
ldd target/release/phrunner
mkdir -p dist/phrunner-linux-x86_64
cp target/release/phrunner php.ini phrunner.toml README.md ROADMAP.md dist/phrunner-linux-x86_64/
# One public launcher; exec replaces it immediately with the selected internal binary.
bash scripts/build-master.sh
cp target/master/release/phrunner-master dist/phrunner-linux-x86_64/
rm -f dist/phrunner-linux-x86_64/saker dist/phrunner-linux-x86_64/sakerphp
rm -f dist/phrunner-linux-x86_64/saker-server
install -m 0755 scripts/sakerphp dist/phrunner-linux-x86_64/saker
ln -s saker dist/phrunner-linux-x86_64/saker-server
ln -s saker dist/phrunner-linux-x86_64/sakerphp
cp -r applications extensions docs deployment compat examples dist/phrunner-linux-x86_64/
mkdir -p dist/phrunner-linux-x86_64/licenses
cp .build/php-8.5.13/LICENSE dist/phrunner-linux-x86_64/licenses/PHP-LICENSE
cp LICENSE dist/phrunner-linux-x86_64/licenses/PHrunner-LICENSE
# Record dynamic system dependencies; only Zend/PHP itself is statically linked.
ldd target/release/phrunner > dist/phrunner-linux-x86_64/system-libraries.txt
tar -C dist -czf dist/phrunner-linux-x86_64.tar.gz phrunner-linux-x86_64
(cd dist && sha256sum phrunner-linux-x86_64.tar.gz > phrunner-linux-x86_64.tar.gz.sha256)
