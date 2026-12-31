#!/bin/sh
# Usage: make-system-deb.sh VERSION ROOT OUTPUT.deb
set -eu
v=$1
root=$(cd "$2" && pwd)
out=$3
w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT

# A system update must never publish launchers without their matching apps.
apps="zenova-files zenova-notes zenova-photos zenova-music zenova-store zenova-code zenova-connect zenova-browser"
for bin in $apps; do
  if [ ! -x "$root/usr/bin/$bin" ]; then
    echo "ERROR: required native app executable is missing: $root/usr/bin/$bin" >&2
    exit 1
  fi
done

for p in \
  usr/lib/zenova \
  usr/share/zenova \
  usr/share/icons/hicolor/256x256/apps/org.zenova.Music.png \
  usr/share/icons/hicolor/256x256/apps/org.zenova.Store.png \
  usr/share/icons/hicolor/256x256/apps/org.zenova.Notes.png \
  usr/share/icons/hicolor/256x256/apps/org.zenova.Code.png \
  usr/share/icons/hicolor/256x256/apps/org.zenova.Settings.png \
  usr/share/plymouth/themes/zenova \
  usr/local/bin/zenova-launchpad \
  usr/local/bin/zenova-wallpaper \
  usr/share/applications/zenova-control-center.desktop \
  usr/share/applications/zenova-update-manager.desktop \
  usr/share/applications/org.zenova.Browser.desktop \
  usr/share/applications/org.zenova.Code.desktop \
  usr/share/applications/org.zenova.Connect.desktop \
  usr/share/applications/org.zenova.Files.desktop \
  usr/share/applications/org.zenova.Music.desktop \
  usr/share/applications/org.zenova.Notes.desktop \
  usr/share/applications/org.zenova.Photos.desktop \
  usr/share/applications/org.zenova.Store.desktop \
  etc/default/grub.d/20-zenova-splash.cfg \
  usr/share/gnome-shell/extensions/zenova-lock@zenova \
  usr/share/gnome-shell/extensions/zenova-control@zenova \
  usr/share/gnome-shell/extensions/zenova-dock@zenova \
  usr/share/gnome-shell/extensions/zenova-desktop@zenova \
  usr/share/backgrounds/zenova.svg \
  usr/share/backgrounds/zenova-dawn.svg \
  usr/share/backgrounds/zenova-day.svg \
  usr/share/backgrounds/zenova-dusk.svg \
  usr/share/backgrounds/zenova-night.svg \
  etc/dconf/db/local.d/00-zenova \
  etc/xdg/mimeapps.list \
  etc/xdg/autostart/zenova-window-buttons.desktop \
  usr/local/share/applications/org.gnome.Settings.desktop; do
  if [ ! -e "$root/$p" ]; then
    echo "ERROR: required Zenova system file is missing: $root/$p" >&2
    exit 1
  fi
  mkdir -p "$w/$(dirname "$p")"
  cp -a "$root/$p" "$w/$p"
done

mkdir -p "$w/usr/bin"
for bin in $apps; do
  install -m 0755 "$root/usr/bin/$bin" "$w/usr/bin/$bin"
done

mkdir "$w/DEBIAN"
printf 'Package: zenova-system\nVersion: %s\nArchitecture: all\nMaintainer: Zenova OS <noreply@github.com>\nDepends: python3, python3-gi, gpgv, libgtk-4-1, libwebkitgtk-6.0-4, gvfs-backends, mpv\nReplaces: zenova-dock-performance\nDescription: Zenova OS desktop, dock, widgets, Settings, branding and native apps\n' "$v" > "$w/DEBIAN/control"
printf '#!/bin/sh\nset -e\nsh /usr/share/zenova/brand.sh\ndconf update || true\nupdate-initramfs -u || true\nupdate-grub || true\n' > "$w/DEBIAN/postinst"
chmod 755 "$w" "$w/DEBIAN" "$w/DEBIAN/postinst"
chmod 644 "$w/DEBIAN/control"
dpkg-deb --root-owner-group --build "$w" "$out" >/dev/null
