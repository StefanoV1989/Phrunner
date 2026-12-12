#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/build-php.sh
export PHP_CONFIG="$PWD/.build/php/bin/php-config"
cargo build --release
ldd target/release/phrunner
mkdir -p dist/phrunner-linux-x86_64
install -m 0555 .build/php/bin/php dist/phrunner-linux-x86_64/php-cli
(cd dist/phrunner-linux-x86_64 && sha256sum php-cli > php-cli.sha256)
cp target/release/phrunner php.ini phrunner.toml README.md ROADMAP.md dist/phrunner-linux-x86_64/
# One public launcher; exec replaces it immediately with the selected internal binary.
bash scripts/build-master.sh
cp target/master/release/phrunner-master dist/phrunner-linux-x86_64/
rm -f dist/phrunner-linux-x86_64/saker dist/phrunner-linux-x86_64/sakerphp
rm -f dist/phrunner-linux-x86_64/saker-server dist/phrunner-linux-x86_64/saker-master
rm -f dist/phrunner-linux-x86_64/sakerserver
install -m 0755 scripts/sakerserver dist/phrunner-linux-x86_64/sakerserver


cp -r applications extensions docs deployment compat examples dist/phrunner-linux-x86_64/
mkdir -p dist/phrunner-linux-x86_64/licenses
cp .build/php-8.5.13/LICENSE dist/phrunner-linux-x86_64/licenses/PHP-LICENSE
cp LICENSE dist/phrunner-linux-x86_64/licenses/PHrunner-LICENSE
# Record dynamic system dependencies; only Zend/PHP itself is statically linked.
ldd target/release/phrunner > dist/phrunner-linux-x86_64/system-libraries.txt
release_dir="$PWD/dist/phrunner-linux-x86_64"
rm -f "$release_dir/release-manifest.json" "$release_dir/release-manifest.sha256"
release_id="$(git rev-parse --verify HEAD)"
target/master/release/phrunner-master installer make-manifest "$release_dir" "$release_id"
(cd "$release_dir" && sha256sum release-manifest.json > release-manifest.sha256)
tar -C dist -czf dist/phrunner-linux-x86_64.tar.gz phrunner-linux-x86_64
(cd dist && sha256sum phrunner-linux-x86_64.tar.gz > phrunner-linux-x86_64.tar.gz.sha256)
