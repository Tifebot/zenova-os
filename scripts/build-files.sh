#!/bin/sh
# Compile Zenova's native Rust GTK 4 apps on Debian trixie and place them in the image tree.
set -eu
cd "$(dirname "$0")/.."

docker run --rm -v "$PWD:/src" debian:trixie sh -ec '
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends curl libgtk-4-dev libwebkitgtk-6.0-dev pkg-config ca-certificates gcc libc6-dev

  # Debian trixie currently ships Rust 1.85, which is too old for some
  # current GTK transitive dependencies (for example field-offset 0.3.8).
  # Install the upstream stable toolchain instead of relying on Debian's
  # older cargo/rustc packages.
  curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable
  . "$HOME/.cargo/env"
  rustc --version
  cargo --version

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
'
