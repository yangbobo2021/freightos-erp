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
export DJANGO_SETTINGS_MODULE=portfold.settings
export PORTFOLD_BROWSER_QUICK=0
mode=${1:-local}
case "$mode" in
    local|--postgres|--sqlite-only|--postgres-only|--browser-only) ;;
    *) echo 'Usage: scripts/verify.sh [--postgres|--sqlite-only|--postgres-only|--browser-only]' >&2; exit 2 ;;
esac
if [ "$mode" != --postgres-only ] && [ "$mode" != --browser-only ]
then
    .venv/bin/ruff check ops portfold manage.py scripts
    .venv/bin/ruff format --check ops portfold manage.py scripts
    .venv/bin/python scripts/reference_scope.py
    .venv/bin/python manage.py makemigrations --dry-run --check
    .venv/bin/python manage.py test
    .venv/bin/python scripts/recovery_check.py
fi
npm --prefix web run build
if [ "$mode" != --postgres-only ] && [ "$mode" != --browser-only ]
then
    .venv/bin/python scripts/launch_check.py
fi
if [ "$mode" = --postgres ] || [ "$mode" = --postgres-only ]
then
    .venv/bin/python scripts/postgres_check.py
fi
if [ "$mode" != --postgres-only ] && [ "$mode" != --sqlite-only ]
then
    npm --prefix web run e2e
    npm --prefix web run e2e:operator
fi
