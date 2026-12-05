#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
version=$(sed -n 's/^version = "\([^"]*\)"$/\1/p' pyproject.toml)
test -n "$version"
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
install -d "$root/DEBIAN" "$root/usr/bin" "$root/usr/lib/appdrop" "$root/usr/share/applications" "$root/usr/share/doc/appdrop" \
  "$root/usr/share/metainfo" "$root/usr/share/icons/hicolor/scalable/apps" "$root/usr/share/icons/hicolor/symbolic/apps"
cat > "$root/DEBIAN/control" <<CONTROL
Package: appdrop
Version: $version
Architecture: all
Maintainer: AppDrop Contributors <Harivignesh-33@users.noreply.github.com>
Depends: python3 (>= 3.12), python3-gi, gir1.2-gtk-4.0 (>= 4.10), gir1.2-adw-1 (>= 1.5), apt, dpkg, sudo, ssh-askpass-gnome
Recommends: squashfs-tools
Section: admin
Priority: optional
Description: Desktop utility for installing local AppImages and Debian packages
CONTROL
cp -R appdrop "$root/usr/lib/appdrop/"
find "$root/usr/lib/appdrop" -type d -name __pycache__ -prune -exec rm -rf {} +
install -m 0644 data/io.github.appdrop.AppDrop.desktop "$root/usr/share/applications/"
install -m 0644 data/io.github.appdrop.AppDrop.metainfo.xml "$root/usr/share/metainfo/"
install -m 0644 data/icons/hicolor/scalable/apps/io.github.appdrop.AppDrop.svg "$root/usr/share/icons/hicolor/scalable/apps/"
install -m 0644 data/icons/hicolor/symbolic/apps/io.github.appdrop.AppDrop-symbolic.svg "$root/usr/share/icons/hicolor/symbolic/apps/"
install -m 0644 LICENSE "$root/usr/share/doc/appdrop/copyright"
cat > "$root/usr/bin/appdrop" <<'LAUNCHER'
#!/bin/sh
PYTHONPATH=/usr/lib/appdrop exec /usr/bin/python3 -m appdrop.main "$@"
LAUNCHER
chmod 0755 "$root/usr/bin/appdrop"
mkdir -p dist
dpkg-deb --root-owner-group --build "$root" "dist/appdrop_${version}_all.deb"
