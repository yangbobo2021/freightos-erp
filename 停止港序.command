#!/bin/sh
# SPDX-FileCopyrightText: 2026 yangbobo2021
set -eu
cd "$(dirname "$0")"
exec .venv/bin/python scripts/local.py stop
