#!/bin/sh
# Reuse already signed assets for unchanged component versions.
set -eu
dist=$1
key=$2
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if gh release view zenova-os-update >/dev/null 2>&1; then
  if ! gh release download zenova-os-update -p SHA256SUMS -p SHA256SUMS.asc -D "$tmp" ||
     ! gpgv --keyring "$key" "$tmp/SHA256SUMS.asc" "$tmp/SHA256SUMS"; then
    echo "Previous feed is not verifiable; rebuilding all packages." >&2
    (cd "$dist" && sha256sum -- ./*.deb app-notes.json | sed 's@  \./@  @' > SHA256SUMS)
    exit 0
  fi
  for asset in "$dist"/*.deb; do
    name=$(basename "$asset")
    digest=$(awk -v n="$name" '$2 == n || $2 == "*" n {print $1; exit}' "$tmp/SHA256SUMS")
    [ -n "$digest" ] || continue
    gh release download zenova-os-update -p "$name" -D "$tmp"
    printf '%s  %s\n' "$digest" "$tmp/$name" | sha256sum -c -
    cp "$tmp/$name" "$asset"
    case "$name" in
      zenova-system_*)
        gh release download zenova-os-update -p NOTES.txt -D "$tmp"
        cp "$tmp/NOTES.txt" "$dist/NOTES.txt"
        ;;
    esac
  done
fi
(cd "$dist" && sha256sum -- ./*.deb app-notes.json | sed 's@  \./@  @' > SHA256SUMS)
