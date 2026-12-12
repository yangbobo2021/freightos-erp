#!/bin/sh
# SPDX-FileCopyrightText: 2026 yangbobo2021
set -eu
cd "$(dirname "$0")/.."
umask 077
if ! command -v uv >/dev/null || ! command -v npm >/dev/null
then
  echo '请先安装 uv 和 Node.js 22.12+（含 npm）。' >&2
  exit 1
fi
mkdir -p .local
export UV_CACHE_DIR="$PWD/.local/uv-cache"
export npm_config_cache="$PWD/.local/npm-cache"
uv sync --frozen --no-dev
npm --prefix web ci --no-fund --no-audit
npm --prefix web run build
if [ "$(uname)" = Darwin ] && xcrun --find swiftc >/dev/null 2>&1
then
  ./scripts/build_reader.sh || echo '可选的本机 OCR 未构建，其他功能可照常运行。' >&2
fi
.venv/bin/python manage.py check
