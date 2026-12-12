#!/bin/sh
# SPDX-FileCopyrightText: 2026 yangbobo2021
set -eu
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
if [ ! -x .venv/bin/gunicorn ] || [ ! -f web/dist/index.html ]
then
  ./scripts/setup.sh
fi
exec .venv/bin/python scripts/local.py open
