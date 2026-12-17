#!/bin/sh
# SPDX-FileCopyrightText: 2026 yangbobo2021
set -eu
cd "$(dirname "$0")/.."
umask 077
export PORTFOLD_ENV=test
export PORTFOLD_SANDBOX=''
export PORTFOLD_OPENAI_API_KEY=""
export PORTFOLD_DATABASE_URL=sqlite:///:memory:
export PORTFOLD_TEST_DISK=1
export PORTFOLD_HOSTS="127.0.0.1,localhost"
export DJANGO_SETTINGS_MODULE=portfold.settings
export PORTFOLD_BROWSER_QUICK=0
mode=${1:-local}
profile=${2:-all}
case "$profile" in
    all|base|operator) ;;
    *) echo 'Choose a verification profile: base, operator or all' >&2; exit 2 ;;
esac
export PORTFOLD_BROWSER_PROFILE=base
case "$mode" in
    local|--postgres|--sqlite-only|--postgres-only|--browser-only) ;;
    *) echo 'Usage: scripts/verify.sh [--postgres|--sqlite-only|--postgres-only|--browser-only] [base|operator|all]' >&2; exit 2 ;;
esac
unset PORTFOLD_CHECK_REVISION
if [ -n "${PORTFOLD_CHECK_RUN:-}" ]; then
    if [ "$profile" != base ]; then
        echo 'Per-test receipts are only available for the base profile.' >&2
        exit 2
    fi
    PORTFOLD_CHECK_REVISION=$(.venv/bin/python scripts/run_evidence.py)
    export PORTFOLD_CHECK_REVISION
fi
if [ "$mode" != --postgres-only ] && [ "$mode" != --browser-only ]
then
    .venv/bin/ruff check ops portfold manage.py scripts
    .venv/bin/ruff format --check ops portfold manage.py scripts
    .venv/bin/python scripts/reference_scope.py
    .venv/bin/python scripts/check_locales.py
    .venv/bin/python scripts/check_boundaries.py
    .venv/bin/python scripts/check_destinations.py
    .venv/bin/python manage.py makemigrations --dry-run --check
    if [ "$profile" != operator ]; then .venv/bin/python scripts/check_suites.py --complete; fi
    .venv/bin/python manage.py test --product="$profile"
    if [ "$profile" != operator ]; then
        .venv/bin/python scripts/recovery_check.py
        .venv/bin/python scripts/upgrade_check.py
    fi
fi
npm --prefix web run build
if [ "$mode" != --postgres-only ] && [ "$mode" != --browser-only ]
then
    if [ "$profile" != operator ]; then .venv/bin/python scripts/launch_check.py; fi
fi
if [ "$mode" = --postgres ] || [ "$mode" = --postgres-only ]
then
    .venv/bin/python scripts/postgres_check.py --product "$profile"
fi
if [ "$mode" != --postgres-only ] && [ "$mode" != --sqlite-only ]
then
    if [ "$profile" != operator ]; then npm --prefix web run e2e; fi
    if [ "$profile" != base ]; then npm --prefix web run e2e:operator; fi
fi
if [ -n "${PORTFOLD_CHECK_RUN:-}" ]; then
    test "$PORTFOLD_CHECK_REVISION" = "$(.venv/bin/python scripts/run_evidence.py)"
    if [ "$mode" = --postgres ]; then
        .venv/bin/python scripts/check_suites.py --complete --observed "$PORTFOLD_CHECK_RUN"
    fi
fi
