# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run the UI on two temporary sandboxes and practice a single authorized cutover."""

import hashlib
import json
import logging
import os
import subprocess
import sys
from contextlib import contextmanager
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from portfold.sandbox import directory, environment

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def serve():
    import django
    from django.conf import settings
    from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
    from django.core.wsgi import get_wsgi_application

    django.setup()
    if not settings.SANDBOX:
        raise RuntimeError("Expected private browser fixture")
    from portfold.verification import forwarding_only

    if os.environ.get("PORTFOLD_TEST_ASSETS") == "isolated":
        settings.ASSETS = ROOT / ".local/test-dist/assets"
        settings.STATICFILES_DIRS = [settings.ASSETS]
    logging.disable(logging.INFO)

    with forwarding_only(), ThreadedWSGIServer(("127.0.0.1", 0), WSGIRequestHandler) as server:
        server.set_app(get_wsgi_application())
        print(server.server_port, flush=True)
        server.serve_forever()


@contextmanager
def listening(env):
    with subprocess.Popen(
        [PY, "-c", "from scripts.browser_cutover import serve; serve()"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            port = int(process.stdout.readline())
            yield {"name": env["PORTFOLD_SANDBOX"], "url": f"http://127.0.0.1:{port}"}
        finally:
            process.terminate()


def move(source, target):
    from django.core.management import call_command

    from ops.continuity.archive import digest
    from ops.models import Enquiry, Membership
    from scripts.departure_check import invoke

    active = invoke("departure", "status")
    (office,) = active["workspaces"]
    admin = Membership.objects.get(workspace_id=office["id"], role="admin")
    pause = invoke("departure", "pause", "--confirm", active["confirm"], "--evidence", "Switch 51")
    bundle = source / "office.zip"
    output = StringIO()
    call_command(
        "handback",
        workspace=office["id"],
        name=office["name"],
        admin=admin.pk,
        evidence="Return 51",
        output=bundle,
        stdout=output,
    )
    checksum = output.getvalue().split()[-1]
    raw = source / "returned.eml"
    subprocess.run(
        [
            PY,
            "-I",
            "-S",
            "scripts/read_handback.py",
            bundle,
            "--sha256",
            checksum,
            "--table",
            "enquiry",
            "--id",
            str(Enquiry.objects.get().pk),
            "--original",
            "original",
            "--output",
            raw,
        ],
        check=True,
    )
    receipts = source / "receipts.json"
    receipts.write_text(
        json.dumps(
            [
                dict(
                    workspace=office["id"],
                    file=bundle.name,
                    sha256=checksum,
                    receipt="Fictional receipt 51",
                )
            ]
        )
    )
    library = source / "copies"

    def plan(*args):
        return invoke("backup_plan", library, *args)

    plan("init", "--hours", 24, "--minimum", 2, "--days", 14, "--drill-days", 7)
    snapshot = plan("run")["created"]
    repeated = plan("run")
    proof = plan("exercise", "--name", snapshot, "--to", target / "portfold.sqlite3")
    plan("hold", "--name", snapshot, "--reason", "Switch 51")
    reviewed = plan("preview")
    current = invoke("departure", "status")
    sealed = invoke(
        "departure",
        "seal",
        "--confirm",
        current["confirm"],
        "--receipts",
        receipts,
        "--repository",
        library,
        "--archive",
        snapshot,
        "--sha256",
        digest(library / "copies" / snapshot),
        "--evidence",
        "Seal 51",
    )
    return dict(
        original=hashlib.sha256(raw.read_bytes()).hexdigest(),
        source=sealed["state"],
        pause=pause["state"],
        sessions=current["temporary"]["sessions"],
        nextCopy=repeated["created"],
        archive=snapshot,
        exercise=proof,
        retention=reviewed,
    )


def report(**fields):
    print(json.dumps(fields), flush=True)


def practice(source, target, quick):
    import django
    from django.apps import apps
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections

    before = environment(source.name, os.environ)
    after = environment(target.name, os.environ)
    if os.environ.get("PORTFOLD_TEST_ASSETS") == "isolated":
        before["PORTFOLD_TEST_ASSETS"] = after["PORTFOLD_TEST_ASSETS"] = "isolated"
    os.environ.clear()
    os.environ.update(before)
    django.setup()
    if settings.LOCAL_DIR != source:
        raise RuntimeError("Wrong test database")
    if quick:
        settings.MIGRATION_MODULES = {a.label: None for a in apps.get_app_configs()}
    from scripts.browser_server import MigrationProgress

    progress = MigrationProgress()
    call_command(
        "migrate", interactive=False, stdout=progress, verbosity=0 if quick else 1, run_syncdb=quick
    )
    progress.progress("ready")

    def destination(*args):
        return json.loads(subprocess.check_output([PY, "manage.py", "departure", *args], env=after))

    try:
        with listening(before) as origin:
            report(origin=origin)
            if sys.stdin.readline().strip() != "move":
                return
            summary = move(source, target)
            with listening(after) as restored:
                state = destination("status")
                report(restored=restored, state=state["state"], **summary)
                if sys.stdin.readline().strip() != "resume":
                    return
                opened = destination(
                    "resume", "--confirm", state["confirm"], "--evidence", "Open 51"
                )
                report(state=opened["state"])
                if sys.stdin.readline().strip() == "finish":
                    from ops.models import Customer, InstanceEvent

                    report(
                        source=InstanceEvent.objects.latest("pk").state,
                        clients=Customer.objects.count(),
                    )
    finally:
        connections.close_all()


if __name__ == "__main__":
    os.chdir(ROOT)
    os.umask(0o077)
    base = ROOT / ".local"
    storage = base / "sandboxes"
    if base.is_symlink() or storage.is_symlink():
        raise RuntimeError("Use private storage")
    storage.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (
        TemporaryDirectory(prefix="origin-", dir=storage) as first,
        TemporaryDirectory(prefix="restore-", dir=storage) as second,
    ):
        practice(
            directory(base, Path(first).name),
            directory(base, Path(second).name),
            os.environ.get("PORTFOLD_BROWSER_QUICK") == "1",
        )
