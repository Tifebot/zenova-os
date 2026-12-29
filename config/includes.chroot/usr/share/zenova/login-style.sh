#!/bin/sh
# Zenova login screen style. Usage: sudo sh login-style.sh        (apply)
#                                   sudo sh login-style.sh /path/photo.jpg  (own wallpaper)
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
wall=/usr/share/backgrounds/zenova.svg
if [ -n "${1:-}" ]; then
  [ -f "$1" ] || { echo "Picture not found: $1" >&2; exit 1; }
  ext=$(printf '%s' "${1##*.}" | tr '[:upper:]' '[:lower:]')
  case "$ext" in jpg|jpeg|png) ;; *) echo "Use a .jpg or .png picture." >&2; exit 1 ;; esac
  wall="$out/wallpaper.$ext"
  install -m644 "$1" "$wall"
fi
overlays=
for res in $(gresource list "$theme" | grep -E '/gnome-shell(-dark|-light)?\.css$'); do
  css="$out/$(basename "$res")"
  gresource extract "$theme" "$res" > "$css"
  cat >> "$css" <<'CSS'

/* Zenova login screen */
#lockDialogGroup { background: #101728 url("file://@WALL@"); background-size: cover; }
.login-dialog .user-widget.vertical .user-icon { width: 112px; height: 112px; border-radius: 99px; }
.login-dialog .user-widget.vertical .user-icon StIcon { icon-size: 112px; }
.login-dialog .user-widget.vertical .user-widget-label { font-size: 17pt; font-weight: 400; color: #ffffff; }
.login-dialog StEntry.login-dialog-prompt-entry { width: 15em; border-radius: 99px !important; padding: 10px 18px; border: none !important; box-shadow: none !important; color: #ffffff; background-color: rgba(255,255,255,0.32) !important; }
CSS
  sed -i "s#@WALL@#$wall#" "$css"
  chmod 644 "$css"
  overlays="${overlays:+$overlays:}$res=$css"
done
[ -n "$overlays" ] || { echo "No theme stylesheet found; nothing changed." >&2; exit 1; }
install -d -o "$user" -g "$(id -gn "$user")" "$home/.config" "$home/.config/systemd" "$home/.config/systemd/user" "$dir"
# Zenova logo at the bottom of the login screen (GNOME places it there).
greeter=/etc/gdm3/greeter.dconf-defaults
logo="logo='/usr/share/pixmaps/zenova.png'"
if [ -f /usr/share/pixmaps/zenova.png ] && [ -f "$greeter" ]; then
  sed -i "s#^logo=''#$logo#" "$greeter"
  grep -qxF "$logo" "$greeter" || printf '\n[org/gnome/login-screen]\n%s\n' "$logo" >> "$greeter"
fi
printf '[Service]\nEnvironment="G_RESOURCE_OVERLAYS=%s"\n' "$overlays" > "$dir/zenova.conf"
chmod 644 "$dir/zenova.conf"
echo "Applied. Restart to see the login screen."
