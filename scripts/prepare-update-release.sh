#!/bin/sh
# Reuse signed assets only when the previous feed contains a verifiable copy.
# New applications and packages absent from the old release remain freshly built.
set -eu
dist=$1
key=$2
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

if gh release view zenova-os-update >/dev/null 2>&1; then
  if ! gh release download zenova-os-update -p SHA256SUMS -p SHA256SUMS.asc -D "$tmp" ||
     ! gpgv --keyring "$key" "$tmp/SHA256SUMS.asc" "$tmp/SHA256SUMS"; then
    echo "Previous feed is not verifiable; publishing freshly built packages." >&2
  else
    for asset in "$dist"/*.deb; do
      [ -f "$asset" ] || continue
      name=$(basename "$asset")
      digest=$(awk -v n="$name" '$2 == n || $2 == "*" n {print $1; exit}' "$tmp/SHA256SUMS")
      [ -n "$digest" ] || continue

      # Older feeds may not contain newly introduced app packages. A missing
      # asset is not fatal: keep the freshly built package in dist.
      if ! gh release download zenova-os-update -p "$name" -D "$tmp"; then
        echo "Previous feed has no $name; keeping freshly built package." >&2
        continue
      fi
      if ! printf '%s  %s\n' "$digest" "$tmp/$name" | sha256sum -c -; then
        echo "Previous $name failed checksum verification; keeping freshly built package." >&2
        rm -f "$tmp/$name"
        continue
      fi
      cp "$tmp/$name" "$asset"
      case "$name" in
        zenova-system_*)
          if gh release download zenova-os-update -p NOTES.txt -D "$tmp"; then
            cp "$tmp/NOTES.txt" "$dist/NOTES.txt"
          fi
          ;;
      esac
    done
  fi
fi

# Generate a complete manifest from the exact assets that will be uploaded.
(cd "$dist" && sha256sum -- ./*.deb app-notes.json | sed 's@  ./@  @' > SHA256SUMS)
