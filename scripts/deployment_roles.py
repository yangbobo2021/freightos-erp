#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check production account separation without depending on a local container daemon."""

import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

from postgres_check import ROOT, disposable


def trial(env, folder):
    for name in ("django", "app_password", "owner_password"):
        (folder / name).write_text(secrets.token_urlsafe(64))
    (folder / "optional_model").touch()
    schema = (ROOT / "deployment/initialize.sql").read_text().replace("/run/secrets/", "")
    subprocess.run(
        ["psql", "-Xq", "-d", "postgres", "--set=ON_ERROR_STOP=on"],
        input=schema,
        cwd=folder,
        env=env,
        text=True,
        check=True,
    )

    def role(name):
        return dict(
            env,
            PORTFOLD_ENV="production",
            PORTFOLD_HOSTS="localhost",
            PORTFOLD_TRUST_PROXY="1",
            PGUSER=f"portfold_{name}",
            PORTFOLD_DATABASE_URL=f"postgresql://portfold_{name}@/portfold",
            PORTFOLD_SECRET_KEY_FILE=str(folder / "django"),
            PORTFOLD_OPENAI_API_KEY_FILE=str(folder / "optional_model"),
            PORTFOLD_DATABASE_PASSWORD_FILE=str(folder / (name + "_password")),
        )

    owner = role("owner")
    app = role("app")

    def run(config, *args, error=False, answer=None):
        result = subprocess.run(
            [sys.executable, *args],
            check=False,
            capture_output=True,
            text=True,
            input=answer,
            env=config,
            start_new_session=True,
        )
        if bool(result.returncode) != error:
            raise RuntimeError(
                f"Unexpected exit {result.returncode} in {args[:3]} {result.stderr[-800:]}"
            )
        return result.stdout

    runtime = ("-m", "deployment.runtime")
    run(owner, "manage.py", "migrate", "--noinput")
    run(owner, *runtime, "grant")
    run(owner, *runtime, "check", error=True)
    run(app, *runtime, "grant", error=True)
    run(app, *runtime, "check")
    run(dict(app, PORTFOLD_SECRET_KEY="conflicting source"), *runtime, "check", error=True)
    run(
        owner,
        "manage.py",
        "bootstrap",
        answer="Pacific forwarding\ncoordinator\nCoordinator\n" + secrets.token_urlsafe(32) + "\n",
    )
    browser = """
from django.conf import settings
from django.test import Client
from django.db import connection,transaction
from ops.continuity import gate
from ops.models import Workspace
assert Workspace.objects.get().name=="Pacific forwarding"
assert settings.PRODUCTION and not settings.ALLOW_SETUP
assert not settings.OPENAI_API_KEY
assert Client(HTTP_HOST="localhost").get("/api/health/",secure=True).json()=={"ok":True}
with transaction.atomic():
 assert gate.serving(writer=True)
with connection.cursor() as c:
 c.execute("SELECT has_table_privilege('django_migrations','INSERT'),has_table_privilege('ops_charge','INSERT')")
 assert c.fetchone()==(False,True)
"""
    run(app, "manage.py", "shell", "-v", "0", "-c", browser)
    run(
        owner,
        "manage.py",
        "shell",
        "-v",
        "0",
        "-c",
        "from ops.continuity.departure import change,current;change('pause',current()['confirm'],'Role test')",
    )
    run(app, *runtime, "check", error=True)
    snap = folder / "paused"
    run(owner, "manage.py", "snapshot", "backup", "--output", snap)
    checked = run(owner, "manage.py", "snapshot", "restore", snap, "--to", "portfoldqa_stage")
    assert "Content matched" in checked
    transferred = {
        k: dict(
            v,
            PORTFOLD_DATABASE_URL=v["PORTFOLD_DATABASE_URL"].rsplit("/", 1)[0]
            + "/portfoldqa_stage",
        )
        for k, v in [("owner", owner), ("app", app)]
    }
    if (
        int(
            subprocess.check_output(
                ["psql", "-XAt", "-d", "postgres", "-c", "SHOW server_version_num"], env=env
            )
        )
        < 150000
    ):
        # PostgreSQL 14 has different default public schema ownership.
        subprocess.run(
            [
                "psql",
                "-Xq",
                "-d",
                "portfoldqa_stage",
                "-v",
                "ON_ERROR_STOP=on",
                "-c",
                "ALTER SCHEMA public OWNER TO portfold_owner",
            ],
            env=env,
            check=True,
        )
    run(transferred["owner"], *runtime, "grant")
    run(transferred["app"], *runtime, "check", error=True)
    run(
        transferred["owner"],
        "manage.py",
        "shell",
        "-v",
        "0",
        "-c",
        "from ops.continuity.departure import change,current;change('resume',current()['confirm'],'Role test')",
    )
    run(transferred["app"], *runtime, "check")
    run(transferred["app"], "manage.py", "shell", "-v", "0", "-c", browser)
    run(app, *runtime, "check", error=True)
    print(
        "PASS owner and app separated, runtime checks, setup, pause, restoring to a second database, grant, explicit resumption with original offline."
    )


def main():
    with (
        disposable() as env,
        tempfile.TemporaryDirectory(prefix="deployment-", dir=ROOT / ".local") as folder,
    ):
        trial(env, Path(folder))


if __name__ == "__main__":
    main()
