#!/bin/sh
# Zenova login screen style. Usage: sudo sh login-style.sh        (apply)
#                                   sudo sh login-style.sh undo   (remove)
# Only adds CSS for the login screen's own user; system theme files are not modified.
set -eu
[ "$(id -u)" = 0 ] || { echo "Run with sudo." >&2; exit 1; }
user=Debian-gdm
home=$(getent passwd "$user" | cut -d: -f6)
[ -n "$home" ] || { echo "Login screen user $user not found." >&2; exit 1; }
dir="$home/.config/systemd/user/org.gnome.Shell@.service.d"
if [ "${1:-}" = undo ]; then
  rm -f "$dir/zenova.conf"
  echo "Removed. Restart to get the old login screen."
  exit 0
fi
theme=/usr/share/gnome-shell/gnome-shell-theme.gresource
out=/var/lib/zenova-login
install -d -m755 "$out"
overlays=
for res in $(gresource list "$theme" | grep -E '/gnome-shell(-dark|-light)?\.css$'); do
  css="$out/$(basename "$res")"
  gresource extract "$theme" "$res" > "$css"
  cat >> "$css" <<'CSS'

/* Zenova login screen */
#lockDialogGroup { background: #101728 url("file:///usr/share/backgrounds/zenova.svg"); background-size: cover; }
.login-dialog .user-icon { border-radius: 99px; }
.login-dialog .login-dialog-prompt-entry { width: 14em; border-radius: 99px; padding: 6px 14px; }
CSS
  chmod 644 "$css"
  overlays="${overlays:+$overlays:}$res=$css"
done
[ -n "$overlays" ] || { echo "No theme stylesheet found; nothing changed." >&2; exit 1; }
install -d -o "$user" -g "$(id -gn "$user")" "$home/.config" "$home/.config/systemd" "$home/.config/systemd/user" "$dir"
printf '[Service]\nEnvironment="G_RESOURCE_OVERLAYS=%s"\n' "$overlays" > "$dir/zenova.conf"
chmod 644 "$dir/zenova.conf"
echo "Applied. Restart to see the login screen."
