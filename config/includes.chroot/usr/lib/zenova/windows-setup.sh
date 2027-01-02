#!/bin/sh
# Run with pkexec. Installs Wine with 32-bit support; never removes packages.
set -eu
export DEBIAN_FRONTEND=noninteractive
dpkg --add-architecture i386
apt-get update
apt-get install -y --no-remove wine wine64 wine32:i386
