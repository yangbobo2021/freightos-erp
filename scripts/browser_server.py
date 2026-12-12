# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Serve a fresh disposable database. Never reuse an application instance."""

import logging
import os
import signal
import sys
import tempfile
from pathlib import Path


def stop(*_):
    raise SystemExit()


def main():
    import django
    from django.core.management import call_command

    base = Path(__file__).resolve().parents[1]
    os.chdir(base)
    sys.path.insert(0, str(base))
    (base / ".local").mkdir(exist_ok=True, mode=0o700)
    signal.signal(signal.SIGTERM, stop)
    with tempfile.TemporaryDirectory(prefix="browser-", dir=base / ".local") as temp:
        os.environ.update(
            DJANGO_SETTINGS_MODULE="portfold.settings",
            PORTFOLD_ENV="test",
            PORTFOLD_DATABASE_URL="sqlite:///" + str(Path(temp) / "test.sqlite3"),
            PORTFOLD_OPENAI_API_KEY="",
            PORTFOLD_HOSTS="127.0.0.1,localhost",
            PORTFOLD_DEBUG="0",
        )
        django.setup()
        # Only the disposable browser server can use current models directly.
        quick = os.environ.get("PORTFOLD_BROWSER_QUICK") == "1"
        if quick:
            from django.apps import apps
            from django.conf import settings

            settings.MIGRATION_MODULES = {a.label: None for a in apps.get_app_configs()}
        call_command("migrate", interactive=False, verbosity=0, run_syncdb=quick)
        logging.disable(logging.INFO)
        call_command("runserver", "127.0.0.1:18467", use_reloader=False, verbosity=0)


if __name__ == "__main__":
    main()
