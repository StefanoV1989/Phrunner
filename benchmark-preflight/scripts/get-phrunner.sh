#!/usr/bin/env bash
set -euo pipefail
mkdir -p results phrunner-bin .cache
sha=24f8c3a1704aa16d436a98aacca6cb1b54973b48fe106f72601add796573aa3b
ini_sha=45b8b46141d5b02eddd2ceea9d7364f84a6dcb6bbeb993fc73587c1111adbef0
verify() { test -f phrunner-bin/phrunner && test -f phrunner-bin/php.ini && ! test -L phrunner-bin/phrunner && ! test -L phrunner-bin/php.ini && printf "%s  %s\n%s  %s\n" "$sha" phrunner-bin/phrunner "$ini_sha" phrunner-bin/php.ini | sha256sum -c -; }
if verify; then chmod +x phrunner-bin/phrunner; sha256sum phrunner-bin/phrunner phrunner-bin/php.ini | tee results/phrunner-sha256.txt; exit 0; fi
rm -rf .cache/phrunner-download phrunner-bin
mkdir -p .cache/phrunner-download phrunner-bin
if gh run download 47374096123 -R StefanoV1989/Phrunner -n phrunner-linux-x86_64 -D .cache/phrunner-download; then
  echo "Downloaded public artifact from GitHub."
else
  echo "GitHub download unavailable; try public artifact mirror, with binary hash verification."
  if curl -fL --retry 1 --max-time 90 'https://nightly.link/StefanoV1989/Phrunner/actions/runs/47374096123/phrunner-linux-x86_64.zip' -o .cache/phrunner-download/artifact.zip; then
    unzip -o .cache/phrunner-download/artifact.zip -d .cache/phrunner-download
  fi
fi
archive=$(find .cache/phrunner-download -name phrunner-linux-x86_64.tar.gz -type f -print -quit)
if [[ -n "$archive" ]]; then
  # Do not execute any unverified files; extract only expected executable and ini.
  tar -xzf "$archive" -C phrunner-bin --strip-components=1 phrunner-linux-x86_64/phrunner phrunner-linux-x86_64/php.ini
fi
if ! verify; then
  if [[ "${ALLOW_SOURCE_BUILD:-false}" != true ]]; then
    echo "::error::Verified public binary unavailable. Source build is disabled to save minutes."
    exit 1
  fi
  echo "Explicit source-build fallback; output hash may differ, record full provenance."
  git clone https://github.com/StefanoV1989/Phrunner.git phrunner-src
  git -C phrunner-src checkout --detach 13a8793c6ebb5875fb4dc74c2380a28dd68a8be9
  sudo apt-get update
  sudo apt-get install -y build-essential pkg-config autoconf bison re2c curl xz-utils libxml2-dev libssl-dev libcurl4-openssl-dev libonig-dev libicu-dev libpq-dev libzip-dev libjpeg-dev libpng-dev libfreetype6-dev libsodium-dev libsqlite3-dev zlib1g-dev
  (cd phrunner-src && bash scripts/build.sh)
  cp phrunner-src/target/release/phrunner phrunner-src/php.ini phrunner-bin/
  git -C phrunner-src rev-parse HEAD > results/phrunner-source.txt
fi
chmod +x phrunner-bin/phrunner
sha256sum phrunner-bin/phrunner phrunner-bin/php.ini | tee results/phrunner-sha256.txt
