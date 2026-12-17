#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One-off, real GLM validation against a new synthetic office. No fixture transport."""

import argparse
import hashlib
import json
import logging
import os
import secrets
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import agent_sample as sample  # noqa: E402
from scripts.check_glm import MODEL, PROVIDER, CheckFailed, observations  # noqa: E402

DEFAULT_JOURNEYS = {
    "enquiry": 2,
    "comparison": 2,
    "finance": 1,
    "language": 1,
    "freight": 1,
    "work": 1,
}
COST = dict(DEFAULT_JOURNEYS, ownership=2, navigation=4)


def setup(sandbox, dist, live):
    if (
        "django" in sys.modules
        or os.environ.get("PORTFOLD_ENV") == "production"
        or os.environ.get("PORTFOLD_SANDBOX")
    ):
        raise CheckFailed("Run this command in a fresh development process.")
    for name in list(os.environ):
        if name.startswith("PORTFOLD_"):
            del os.environ[name]
    file = Path(sandbox.name) / "synthetic.sqlite3"
    if file.exists() or file.is_symlink() or not (dist / "index.html").is_file():
        raise CheckFailed("Check the new temporary directory and the selected web build.")
    os.environ.update(
        DJANGO_SETTINGS_MODULE="portfold.settings",
        PORTFOLD_ENV="local",
        PORTFOLD_DATABASE_URL="sqlite:///" + str(file),
        PORTFOLD_SECRET_KEY=secrets.token_urlsafe(64),
        PORTFOLD_AI_PROVIDER=PROVIDER,
        PORTFOLD_LOCAL_GLM="1" if live else "0",
        PORTFOLD_GLM_TRAINING_ONLY="1",
        PORTFOLD_HOSTS="testserver,127.0.0.1",
    )
    import django

    django.setup()
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connection

    from ops.foundation import providers
    from ops.models import Workspace

    sample.isolated_db(connection, sandbox)
    if settings.PRODUCTION or settings.SANDBOX or connection.introspection.table_names():
        raise CheckFailed("Refusing to migrate a nonempty or operational database.")
    if not settings.AI_TRAINING_ONLY or providers.model() != MODEL or settings.LOCAL_GLM != live:
        raise CheckFailed("Cannot verify provider isolation.")
    if live and not providers.configured():
        raise CheckFailed("No local standard GLM key. No request made.")
    settings.ASSETS = dist / "assets"
    settings.STATICFILES_DIRS = [settings.ASSETS]
    call_command("migrate", interactive=False, verbosity=0)
    sample.isolated_db(connection, sandbox)
    if Workspace.objects.exists():
        raise CheckFailed("Expected a new database with no other offices.")


class Handler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = False
    request_queue_size = 40


@contextmanager
def serve():
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application

    app = StaticFilesHandler(get_wsgi_application())
    with make_server("127.0.0.1", 0, app, server_class=Server, handler_class=Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


def budget(office, maximum):
    from django.db.models.signals import pre_save

    from ops.models import Audit

    def limit(sender, instance, **kwargs):
        if instance.action != "model_request":
            return
        if (
            instance.workspace_id != office.pk
            or not office.training
            or instance.changes.get("provider") != PROVIDER
            or instance.changes.get("model") != MODEL
            or instance.changes.get("scope") not in ("context", "tool_results")
            or Audit.objects.filter(action="model_request").count() >= maximum
        ):
            raise CheckFailed("External call outside authorised journey budget.")

    pre_save.connect(limit, sender=Audit, weak=False)


def receipts():
    from ops.models import Audit

    logs = []
    for action in Audit.objects.filter(action="model_request").order_by("pk"):
        result = Audit.objects.filter(action="model_result", target=action.pk).first()
        data = result.changes if result else {}
        logs.append(
            dict(
                id=action.pk,
                provider=action.changes["provider"],
                scope=action.changes["scope"],
                **{
                    key: data.get(key)
                    for key in (
                        "status",
                        "served_model",
                        "elapsed_ms",
                        "usage",
                        "failure",
                        "stage",
                        "diagnostic",
                    )
                },
            )
        )
    return logs


def evidence_digests(output):
    """Bind the browser observations to this run, including partial failures."""
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(output.iterdir())
        if p.is_file() and (p.suffix == ".png" or p.name in ("browser.json", "browser.log"))
    }


def revision():
    rev = subprocess.run(
        ["git", "rev-parse", "HEAD"], stdout=subprocess.PIPE, check=True, text=True
    )
    return dict(
        commit=rev.stdout.strip(),
        dirty=bool(subprocess.check_output(["git", "status", "--porcelain"])),
    )


def run_browser(inputs, output):
    # No provider key, operator environment or persisted browser profile crosses this boundary.
    env = {
        k: os.environ[k]
        for k in ("HOME", "PATH", "TMPDIR", "LANG", "LC_ALL", "PLAYWRIGHT_BROWSERS_PATH")
        if k in os.environ
    }
    with serve() as origin, (output / "browser.log").open("w") as log:
        proc = subprocess.run(
            ["node", str(ROOT / "web/scripts/check-agent.mjs")],
            cwd=ROOT,
            env=env,
            text=True,
            input=json.dumps(dict(**inputs, origin=origin)),
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=540,
        )
    if proc.returncode or not (output / "browser.json").is_file():
        raise CheckFailed("Browser journey failed. Check the local browser log and screenshots.")
    return json.loads((output / "browser.json").read_text())


def execute(options, report, output, sandbox):
    dist = ROOT / (".local/test-dist" if options.isolated_assets else "web/dist")
    setup(sandbox, dist, options.live)
    from django.contrib.auth.models import User
    from django.db import connection

    from ops.accounts import initialize
    from ops.dialogue.models import WorkTurn

    sample.isolated_db(connection, sandbox)
    login = dict(username="training-operator", password=secrets.token_urlsafe(25))
    user = User.objects.create_user(**login, first_name="林航")
    office = initialize("澜星货代 · 虚构培训", user, training=True)
    maximum = sum(COST[x] for x in options.journeys) if options.live else 0
    budget(office, maximum)
    fixture = sample.populate(
        user, office, sandbox, live=options.live, ownership="ownership" in options.journeys
    )
    if fixture.get("duties"):
        report["duties"] = fixture["duties"]
    baseline = sample.snapshot(sandbox)
    report.update(
        database="new migrated SQLite",
        training=True,
        extensions=office.extensions,
        assets=hashlib.sha256((dist / "index.html").read_bytes()).hexdigest(),
        before=baseline,
        budget=maximum,
    )
    try:
        results = run_browser(
            dict(
                credentials=login,
                fixture=fixture,
                output=str(output),
                live=options.live,
                journeys=options.journeys,
                channel=options.browser,
            ),
            output,
        )
    finally:
        after = sample.snapshot(sandbox)
        report.update(
            after=after,
            changed_tables=[k for k in baseline if baseline[k] != after[k]],
            calls=receipts(),
        )
    if report["changed_tables"]:
        raise CheckFailed("Unexpected changes to business records.")
    report["usage"] = observations(office.pk, maximum)
    if options.live:
        if "navigation" in options.journeys:
            persisted = {}
            threads = set()
            for turn in WorkTurn.objects.filter(workspace=office, kind="answer"):
                interaction = turn.reply.get("interaction") or {}
                if not interaction.get("view", {}).get("destination"):
                    continue
                if turn.snapshot.get("view") != interaction["view"]:
                    raise CheckFailed("The restored destination differs from the navigation reply.")
                threads.add(turn.thread_id)
                persisted[str(turn.reply["model_call"]["id"])] = interaction["view"]["destination"]
            if len(threads) != 1 or len(persisted) != COST["navigation"]:
                raise CheckFailed("Navigation must persist on the same task.")
            report["navigation"] = persisted
        ids = [c["id"] for result in results for c in result["calls"]]
        if (
            ids != [c["id"] for c in report["calls"]]
            or any(
                not call["usage"]
                or call["usage"].get("input", 0) <= 0
                or call["usage"].get("output", 0) <= 0
                for call in report["calls"]
            )
            or len(results) != WorkTurn.objects.filter(kind="answer").count()
            or not all(r["passed"] for r in results)
        ):
            raise CheckFailed("Missing visible answers, usage or matching model receipts.")
    elif results:
        raise CheckFailed("A preparation run must not contain model replies.")
    report.update(passed=True, answered=len(results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--live",
        action="store_true",
        help="Contact paid GLM on synthetic data only. At most eight calls.",
    )
    action.add_argument(
        "--prepare-only",
        action="store_true",
        help="Run migrations, data and real page checks without calling any model.",
    )
    parser.add_argument("--journey", action="append", dest="journeys", choices=list(COST))
    parser.add_argument(
        "--isolated-assets", action="store_true", help="Use .local/test-dist from a separate build."
    )
    parser.add_argument("--browser", choices=("chrome", "chromium"), default="chromium")
    options = parser.parse_args()
    if options.journeys and len(options.journeys) != len(set(options.journeys)):
        parser.error("Specify each journey at most once.")
    options.journeys = options.journeys or list(DEFAULT_JOURNEYS)
    if sum(COST[j] for j in options.journeys) > 8:
        parser.error("Select journeys totaling at most eight requests.")
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    os.chdir(ROOT)
    output = (
        ROOT
        / ".local"
        / "agent-checks"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3))
    )
    output.mkdir(mode=0o700, parents=True)
    report = dict(
        **revision(),
        mode="live" if options.live else "prepare",
        model=MODEL,
        passed=False,
        journeys=options.journeys if options.live else [],
        started=datetime.now(UTC).isoformat(),
    )
    print(f"Evidence {output}", flush=True)
    try:
        with tempfile.TemporaryDirectory(
            prefix="agent-training-", dir=ROOT / ".local"
        ) as sandbox_path:
            from types import SimpleNamespace

            try:
                execute(options, report, output, SimpleNamespace(name=sandbox_path))
            finally:
                if "django.db" in sys.modules:
                    from django.db import connections

                    connections.close_all()
    except (CheckFailed, subprocess.TimeoutExpired) as exc:
        report["reason"] = (
            "Browser timeout" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        )
    finally:
        report["files"] = evidence_digests(output)
        report["finished"] = datetime.now(UTC).isoformat()
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        "PASS" if report["passed"] else "FAIL",
        report.get("reason", ""),
        len(report.get("calls", [])),
        "GLM requests",
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
