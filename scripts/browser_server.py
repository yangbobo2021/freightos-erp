# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Serve a fresh disposable database. Never reuse an application instance."""

import logging
import os
import secrets
import signal
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path


class MigrationProgress:
    """Report periodic schema milestones without logging database or application data."""

    def __init__(self):
        self.start = time.monotonic()
        self.applied = 0
        self.progress("begin")

    def progress(self, step):
        duration = time.monotonic() - self.start
        print(
            f"Browser schema {step} ({self.applied} applied, {duration:.1f}s)",
            file=sys.stderr,
            flush=True,
        )

    def write(self, chunk):
        if chunk.strip() == "OK":
            self.applied += 1
            if self.applied % 25 == 0:
                self.progress("migrating")

    def flush(self):
        pass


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
            PORTFOLD_SANDBOX="",
            PORTFOLD_SECRET_KEY=secrets.token_urlsafe(56),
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
        progress = MigrationProgress()
        call_command(
            "migrate",
            interactive=False,
            verbosity=0 if quick else 1,
            stdout=progress,
            run_syncdb=quick,
        )
        progress.progress("ready")
        extended = os.environ.get("PORTFOLD_BROWSER_PROFILE") == "operator"
        if extended:
            from django.db.models.signals import post_save

            from ops.models import Workspace
            from ops.product import OPTIONS

            # Only the isolated operator fixture gets an explicit grant. A fresh
            # office or a production DB must never inherit another firm's modules.
            def grant(sender, instance, created, **kw):
                if created and instance.name == "澜桥物流验收":
                    call_command(
                        "product_scope",
                        "--workspace",
                        str(instance.pk),
                        "--set",
                        *OPTIONS,
                        "--revision",
                        str(instance.version),
                        "--evidence",
                        "Browser operator fixture",
                    )
                    instance.refresh_from_db()

            post_save.connect(grant, sender=Workspace, weak=False)
        logging.disable(logging.INFO)
        # The only provider for disposable browser sessions is an in-process fixture.
        from unittest.mock import patch

        from django.test import override_settings

        from portfold.verification import forwarding_only
        from scripts.fixture_provider import respond

        provider = os.environ.get("PORTFOLD_BROWSER_PROVIDER", "openai")
        if provider not in ("openai", "bigmodel", "none"):
            raise RuntimeError("Unknown offline fixture")
        assets = {}
        if os.environ.get("PORTFOLD_TEST_ASSETS") == "isolated":
            path = base / ".local/test-dist/assets"
            if not path.is_dir():
                raise RuntimeError("Build .local/test-dist before using isolated assets")
            assets = dict(ASSETS=path, STATICFILES_DIRS=[path])
        with (
            nullcontext() if extended else forwarding_only(),
            patch("ops.assistant.httpx.post", new=respond),
            override_settings(
                AI_PROVIDER="openai" if provider == "openai" else "bigmodel",
                GLM_API_KEY="local-glm-fixture" if provider == "bigmodel" else "",
                LOCAL_GLM=provider == "none",
                LOCAL_GLM_AVAILABLE=lambda: False,
                LOCAL_GLM_READ=lambda: "",
                AI_TRAINING_ONLY=provider == "none",
                OPENAI_API_KEY="local-browser-fixture" if provider == "openai" else "",
                OPENAI_MODEL="offline-browser-fixture",
                **assets,
            ),
        ):
            call_command("runserver", "127.0.0.1:18467", use_reloader=False, verbosity=0)


if __name__ == "__main__":
    main()
