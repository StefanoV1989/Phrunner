#!/bin/bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/package" "$tmp/bin"
install -m 0755 "$root/scripts/sakerphp" "$tmp/package/sakerphp"
for n in phrunner phrunner-master; do
    printf '#!/bin/sh\nprintf "%%s\\n" "%s" "$@"\n' "$n" > "$tmp/package/$n"
    chmod +x "$tmp/package/$n"
done
ln -s "$tmp/package/sakerphp" "$tmp/bin/sakerphp"
s="$tmp/bin/sakerphp"
assert() { local expected="$1"; shift; [[ "$("$s" "$@")" == "$expected" ]]; }
assert $'phrunner\n--php-version' version
assert $'phrunner-master\nruntime-list\nmaster.toml' versions master.toml
assert $'phrunner-master\nruntime-install\nmaster.toml\nphp85\nmanifest.toml\nstore\nabc' install master.toml php85 manifest.toml store abc
assert $'phrunner-master\nruntime-package-check\nmanifest.toml\nabc' package check manifest.toml abc
for sub in capture plan stage approve; do
    assert "$(printf 'phrunner-master\nphp-config-%s\narg with spaces' "$sub")" config "$sub" 'arg with spaces'
done
assert $'phrunner\n--ini-inventory' config inventory
assert $'phrunner\n--ini-defaults' config defaults
assert $'phrunner\n--ini-check\n8.5.13' config validate 8.5.13
assert $'phrunner\n--check-config\nfile.toml' config check file.toml
assert  extension install arg
assert $'phrunner-master\nextension-import\narg' extension import arg
assert $'phrunner\n--ini-inventory-managed\n8.5.13' extension inventory 8.5.13
assert $'phrunner-master\n--config\nmaster.toml' host --config master.toml
assert $'phrunner\nserve\n--config\nsites.toml' serve --config sites.toml
assert $'phrunner\n--config\npath with spaces' run --config 'path with spaces'
if "$s" runtime-install; then exit 1; fi
if "$s" php version; then exit 1; fi
"$s" --help | grep -q "sakerphp install"
if "$s" config unsupported; then exit 1; fi
rm "$tmp/package/phrunner"
if "$s" version; then exit 1; fi
assert $'phrunner-master\nruntime-list\nmaster.toml' versions master.toml
echo SAKER_PUBLIC_PHP_CLI_OK
phrunner-master\ntls-rotate\narg with spaces' tls rotate 'arg with spaces'
assert  extension install arg
assert $'phrunner-master\nextension-import\narg' extension import arg
assert $'phrunner\n--ini-inventory-managed\n8.5.13' extension inventory 8.5.13
assert $'phrunner-master\n--config\nmaster.toml' host --config master.toml
assert $'phrunner\nserve\n--config\nsites.toml' serve --config sites.toml
assert $'phrunner\n--config\npath with spaces' run --config 'path with spaces'
if "$s" runtime-install; then exit 1; fi
if "$s" php version; then exit 1; fi
"$s" --help | grep -q "sakerphp install"
if "$s" config unsupported; then exit 1; fi
rm "$tmp/package/phrunner"
if "$s" version; then exit 1; fi
assert $'phrunner-master\nruntime-list\nmaster.toml' versions master.toml
echo SAKER_PUBLIC_PHP_CLI_OK
phrunner-master\nextension-install\narg' extension install arg
assert $'phrunner-master\nextension-import\narg' extension import arg
assert $'phrunner\n--ini-inventory-managed\n8.5.13' extension inventory 8.5.13
assert $'phrunner-master\n--config\nmaster.toml' host --config master.toml
assert $'phrunner\nserve\n--config\nsites.toml' serve --config sites.toml
assert $'phrunner\n--config\npath with spaces' run --config 'path with spaces'
if "$s" runtime-install; then exit 1; fi
if "$s" php version; then exit 1; fi
"$s" --help | grep -q "sakerphp install"
if "$s" config unsupported; then exit 1; fi
rm "$tmp/package/phrunner"
if "$s" version; then exit 1; fi
assert $'phrunner-master\nruntime-list\nmaster.toml' versions master.toml
echo SAKER_PUBLIC_PHP_CLI_OK
