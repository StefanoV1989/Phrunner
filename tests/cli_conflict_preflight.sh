#!/bin/bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
check="$root/deployment/check-cli-conflicts.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/clean" "$tmp/occupied"
PATH="$tmp/clean" /bin/bash "$check"
assert_conflict() {
    local output
    if output="$(PATH="$1" /bin/bash "$check" 2>&1)"; then
        printf '%s\n' 'Expected collision rejection' >&2
        exit 1
    fi
    [[ "$output" == *"CLI name occupied:"* ]]
}
printf 'other tool\n' > "$tmp/occupied/sakerphp"
assert_conflict "$tmp/clean:$tmp/occupied"
[[ "$(cat "$tmp/occupied/sakerphp")" == 'other tool' ]]
rm "$tmp/occupied/sakerphp"
ln -s "$tmp/missing" "$tmp/occupied/sakerphp"
assert_conflict "$tmp/occupied:$tmp/clean"
[[ -L "$tmp/occupied/sakerphp" ]]
rm "$tmp/occupied/sakerphp"
ln -s "$tmp/missing" "$tmp/occupied/saker-master"
# Old unused command is no longer a public installation destination.
PATH="$tmp/occupied:$tmp/clean" /bin/bash "$check"
[[ -L "$tmp/occupied/saker-master" ]]
rm "$tmp/occupied/saker-master"
mkdir "$tmp/occupied/sakerphp"
assert_conflict "$tmp/occupied"
rmdir "$tmp/occupied/sakerphp"
(
    cd "$tmp/occupied"
    printf 'local tool\n' > sakerphp
    assert_conflict "$tmp/clean:"
)
if /bin/bash "$check" unexpected; then exit 1; fi
printf 'other tool\n' > "$tmp/occupied/saker-server"
assert_conflict "$tmp/occupied:$tmp/clean"
[[ "$(cat "$tmp/occupied/saker-server")" == 'other tool' ]]
rm "$tmp/occupied/saker-server"
printf 'other tool\n' > "$tmp/occupied/saker"
assert_conflict "$tmp/occupied:$tmp/clean"
[[ "$(cat "$tmp/occupied/saker")" == 'other tool' ]]
printf '%s\n' 'SAKER_CLI_CONFLICT_PREFLIGHT_OK'
