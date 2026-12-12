#!/bin/sh
# SPDX-FileCopyrightText: 2026 yangbobo2021
set -eu
cd "$(dirname "$0")/.."
umask 077
export PORTFOLD_ENV=test
export PORTFOLD_OPENAI_API_KEY=""
export PORTFOLD_DATABASE_URL=sqlite:///:memory:
export PORTFOLD_TEST_DISK=1
export PORTFOLD_HOSTS="127.0.0.1,localhost"
.venv/bin/ruff check ops portfold manage.py scripts
.venv/bin/ruff format --check ops portfold manage.py scripts
.venv/bin/python scripts/reference_scope.py
.venv/bin/python manage.py makemigrations --dry-run --check
.venv/bin/python manage.py test
.venv/bin/python scripts/recovery_check.py
npm --prefix web run build
.venv/bin/python scripts/launch_check.py
if [ "${1:-}" = --postgres ]
then
    .venv/bin/python scripts/postgres_check.py
fi
npm --prefix web run e2e
