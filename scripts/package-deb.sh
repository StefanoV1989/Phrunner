#!/usr/bin/env bash
# Build a native Debian package from the local verified full release.
# Build on the target distribution: ELF ABI dependencies are not portable
# across arbitrary Debian/Ubuntu versions.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
[[ $# -eq 2 && "$(id -u)" != 0 && "$(dpkg --print-architecture)" == amd64 ]]
version="$1"; expected="$2"
dpkg --validate-version "$version"
[[ "$version" =~ ^[0-9][A-Za-z0-9.+~:-]*$ && "$version" != *:* ]]
[[ "$expected" =~ ^[0-9a-f]{64}$ ]]
source="$root/dist/phrunner-linux-x86_64"
"$source/phrunner-master" installer check "$source" "$expected" >/dev/null
mkdir -p "$root/dist"
tmp="$(mktemp -d "$root/dist/.deb.XXXXXXXX")"
trap 'rm -rf -- "$tmp"' EXIT
pkg="$tmp/pkg"
install -d -m 0755 "$pkg/DEBIAN" "$pkg/usr/lib/sakerserver" "$pkg/usr/lib/systemd/system" "$pkg/usr/bin" "$pkg/usr/share/doc/sakerserver" "$tmp/debian"
for f in phrunner phrunner-master php-cli sakerserver; do
    install -m 0555 "$source/$f" "$pkg/usr/lib/sakerserver/$f"
done
for f in php.ini release-manifest.json; do
    install -m 0644 "$source/$f" "$pkg/usr/lib/sakerserver/$f"
done
ln -s ../lib/sakerserver/sakerserver "$pkg/usr/bin/sakerserver"
ln -s ../lib/sakerserver/sakerserver "$pkg/usr/bin/tensekai"
sed 's|/opt/saker/current/phrunner-master|/usr/lib/sakerserver/phrunner-master|; /^# Standalone layout/d' \
    deployment/sakerserver.service.example > "$pkg/usr/lib/systemd/system/sakerserver.service"
for f in preinst postinst prerm postrm; do
    sh -n "deployment/debian/$f"
    install -m 0755 "deployment/debian/$f" "$pkg/DEBIAN/$f"
done
install -m 0644 LICENSE "$pkg/usr/share/doc/sakerserver/copyright"
install -m 0644 "$source/licenses/PHP-LICENSE" "$pkg/usr/share/doc/sakerserver/PHP-LICENSE"
cat > "$tmp/debian/control" <<'EOF'
Source: sakerserver
Section: httpd
Priority: optional
Maintainer: Saker Server maintainers <maintainers@invalid.example>
Standards-Version: 4.6.2

Package: sakerserver
Architecture: amd64
Description: Native isolated PHP application server
EOF
deps="$(cd "$tmp" && dpkg-shlibdeps -O -e"$pkg/usr/lib/sakerserver/phrunner" -e"$pkg/usr/lib/sakerserver/phrunner-master" -e"$pkg/usr/lib/sakerserver/php-cli")"
deps="$(printf '%s\n' "$deps" | sed -n 's/^shlibs:Depends=//p')"
[[ -n "$deps" ]]
# Placeholder maintainer is for development artifacts; set verified release
# maintainer metadata before official publishing.
maintainer="$(printf '%s' 'Saker Server maintainers <maintainers@invalid.example>')"
cat > "$pkg/DEBIAN/control" <<EOF
Package: sakerserver
Version: $version
Architecture: amd64
Section: httpd
Priority: optional
Maintainer: $maintainer
Depends: $deps, systemd, coreutils
Installed-Size: $(du -sk "$pkg/usr" | cut -f1)
Description: Native isolated PHP application server
 Bundled Rust server and native ZTS PHP runtime with systemd supervision.
 Requires administrator configuration and a compatible cgroup v2 host.
EOF
# The packaged copy is identical to the independently verified release.
"$source/phrunner-master" installer check "$pkg/usr/lib/sakerserver" "$expected" >/dev/null
dest="$root/dist/sakerserver_$version"_amd64.deb
[[ ! -e "$dest" && ! -L "$dest" ]]
dpkg-deb --root-owner-group --build "$pkg" "$tmp/package.deb"
# Hard-link publication cannot overwrite another build.
ln "$tmp/package.deb" "$dest"
printf '%s\n' "$dest"
