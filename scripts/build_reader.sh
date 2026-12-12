#!/bin/sh
# SPDX-FileCopyrightText: 2026 yangbobo2021
set -eu
cd "$(dirname "$0")/.."
umask 077
if [ "$(uname)" != "Darwin" ]; then
  printf '%s\n' "The optional Vision reader requires macOS." >&2
  exit 2
fi
mkdir -p .local
xcrun swiftc -O -module-cache-path "$PWD/.local/swift-cache" native/Reader.swift -o .local/portfold-reader
printf '%s\n' "Built .local/portfold-reader"
