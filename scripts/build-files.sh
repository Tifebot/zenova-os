#!/bin/sh
# Compile Zenova's native Rust GTK 4 apps on Debian trixie and place them in the image tree.
set -eu

ROOT="$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)"
if [ ! -d "$ROOT/apps/zenova-files" ]; then
  echo "ERROR: Zenova app sources are missing from $ROOT/apps." >&2
  exit 1
fi

# Use --mount instead of -v so Docker validates the exact host source path.
# Feed the container script through stdin: this avoids nested-quote bugs when
# comments or commands contain apostrophes.
docker run -i --rm \
  --mount "type=bind,source=$ROOT,target=/src" \
  debian:trixie sh -s <<'CONTAINER_SCRIPT'
set -eu

apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  curl libgtk-4-dev libwebkitgtk-6.0-dev pkg-config ca-certificates gcc libc6-dev

# Debian trixie ships Rust 1.85, which is too old for some current GTK
# transitive dependencies (for example field-offset 0.3.8). Install stable.
curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | \
  sh -s -- -y --profile minimal --default-toolchain stable
. "$HOME/.cargo/env"
rustc --version
cargo --version

if [ ! -d /src/apps/zenova-files ]; then
  echo "ERROR: /src/apps/zenova-files is not visible inside the build container." >&2
  echo "Mounted source root: /src" >&2
  ls -la /src >&2 || true
  exit 1
fi

for app in zenova-files zenova-notes zenova-photos zenova-music zenova-store zenova-code zenova-connect zenova-browser; do
  echo "==> Building $app"
  cd "/src/apps/$app"
  if [ -f Cargo.lock ]; then
    cargo build --release --locked --target-dir /tmp/target
  else
    cargo build --release --target-dir /tmp/target
  fi
  install -Dm755 "/tmp/target/release/$app" "/src/config/includes.chroot/usr/bin/$app"
done
CONTAINER_SCRIPT

# Generate the same component versions for the ISO and signed update feed.
python3 "$ROOT/scripts/app-versions.py"
