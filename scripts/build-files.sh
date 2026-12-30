#!/bin/sh
# Compile Zenova Files on Debian trixie and place it in the image tree.
set -eu
cd "$(dirname "$0")/.."
docker run --rm -v "$PWD:/src" -w /src/apps/zenova-files debian:trixie sh -ec '
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends cargo libgtk-4-dev pkg-config ca-certificates gcc libc6-dev
  cargo build --release --locked --target-dir /tmp/target
  install -Dm755 /tmp/target/release/zenova-files /src/config/includes.chroot/usr/bin/zenova-files'
