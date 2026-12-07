#!/bin/bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/package" "$tmp/bin"
install -m 0755 "$root/scripts/saker" "$tmp/package/saker"
for n in phrunner phrunner-master; do
    printf '#!/bin/sh\nprintf "%%s\\n" "%s" "$@"\n' "$n" > "$tmp/package/$n"
    chmod +x "$tmp/package/$n"
done
ln -s "$tmp/package/saker" "$tmp/bin/saker"
s="$tmp/bin/saker"
assert() { local expected="$1"; shift; [[ "$("$s" "$@")" == "$expected" ]]; }
assert $'phrunner\n--php-version' php version
assert $'phrunner-master\nruntime-list\nmaster.toml' php versions master.toml
assert $'phrunner-master\nruntime-install\nmaster.toml\nphp85\nmanifest.toml\nstore\nabc' php install master.toml php85 manifest.toml store abc
assert $'phrunner-master\nruntime-package-check\nmanifest.toml\nabc' php package check manifest.toml abc
for sub in capture plan stage approve; do
    assert "$(printf 'phrunner-master\nphp-config-%s\narg with spaces' "$sub")" php config "$sub" 'arg with spaces'
done
assert $'phrunner\n--ini-inventory' php config inventory
assert $'phrunner\n--ini-defaults' php config defaults
assert $'phrunner\n--ini-check\n8.5.13' php config validate 8.5.13
assert $'phrunner\n--check-config\nfile.toml' php config check file.toml
assert $'phrunner-master\nextension-install\narg' php extension install arg
assert $'phrunner-master\nextension-import\narg' php extension import arg
assert $'phrunner\n--ini-inventory-managed\n8.5.13' php extension inventory 8.5.13
assert $'phrunner-master\n--config\nmaster.toml' php host --config master.toml
assert $'phrunner\nserve\n--config\nsites.toml' php serve --config sites.toml
assert $'phrunner\n--config\npath with spaces' php run --config 'path with spaces'
if "$s" runtime-install; then exit 1; fi
if "$s" php config unsupported; then exit 1; fi
rm "$tmp/package/phrunner"
if "$s" php version; then exit 1; fi
assert $'phrunner-master\nruntime-list\nmaster.toml' php versions master.toml
echo SAKER_PUBLIC_PHP_CLI_OK
