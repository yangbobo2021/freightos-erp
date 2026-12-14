# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise disposition through real management commands in a disposable drill instance."""

import json
from io import StringIO
from pathlib import Path
from zipfile import ZipFile

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, override_settings

from ops.continuity import archive
from ops.models import InstanceEvent, Membership
from scripts.recovery_cases import handback
from scripts.recovery_work import private_instance


def invoke(*args, reject=None):
    result = StringIO()
    try:
        call_command(*map(str, args), stdout=result)
    except CommandError as error:
        if not reject or reject not in str(error):
            raise
        return None
    if reject:
        raise AssertionError("Transition should fail: " + reject)
    return json.loads(result.getvalue())


@override_settings(ALLOWED_HOSTS=["testserver"])
def exercise(directory, target):
    private_instance()
    path = Path(directory)
    library = path / "repository"
    receipts = path / "receipts.json"
    request = Client()
    assert request.get("/api/health/").status_code == 200
    initial = invoke("departure", "status")
    assert {w["name"] for w in initial["workspaces"]} == {
        "Air drill",
        "Ocean drill",
        "Testing only",
    }
    pause = invoke(
        "departure", "pause", "--confirm", initial["confirm"], "--evidence", "Rehearsal T1"
    )
    assert pause["state"] == "paused" and request.get("/api/health/").status_code == 503
    invoke("backup_plan", library, "init")
    invoke("backup_plan", library, "run")
    rows = []
    for w in initial["workspaces"]:
        if w["training"]:
            continue
        actor = Membership.objects.get(workspace_id=w["id"], role="admin")
        output = path / f"office-{w['id']}.zip"
        call_command(
            "handback",
            workspace=w["id"],
            name=w["name"],
            admin=actor.pk,
            evidence="Drill " + w["name"],
            output=output,
            stdout=StringIO(),
        )
        with ZipFile(output) as z:
            handback(z, w["name"])
            tables = json.loads(z.read("manifest.json"))["tables"]
            assert all(
                tables[table]["rows"]
                for table in (
                    "charge",
                    "brief",
                    "audit",
                    "shipment",
                    "payment",
                    "document",
                    "accountentry",
                )
            ), (w["name"], [k for k, v in tables.items() if v["rows"]])
        rows.append(
            dict(
                workspace=w["id"],
                file=output.name,
                sha256=archive.digest(output),
                receipt="Returned to " + w["name"],
            )
        )
    assert len(rows) == 2
    plan = invoke("departure", "status")
    assert plan["temporary"] == dict(
        sessions=0, employee_invites=0, portal_invites=0, agency_invites=0
    )
    fresh = invoke("backup_plan", library, "run", "--force")["latest"]
    sealed = path / "repository" / "copies" / fresh
    sha = archive.digest(sealed)

    def seal(reject=None):
        return invoke(
            "departure",
            "seal",
            "--evidence",
            "Drill outcome approved",
            "--confirm",
            plan["confirm"],
            "--receipts",
            receipts,
            "--repository",
            library,
            "--archive",
            fresh,
            "--sha256",
            sha,
            reject=reject,
        )

    receipts.write_text(json.dumps(rows[:1]))
    seal("one receipt")
    receipts.write_text(json.dumps(rows[:1] * 2))
    seal("Repeated")
    receipts.write_text(json.dumps([rows[0], dict(rows[1], file=rows[0]["file"])]))
    seal("file differs")
    receipts.write_text(json.dumps(rows))
    seal("Protect and exercise")
    certification = invoke("backup_plan", library, "exercise", "--name", fresh, "--to", target)
    assert certification["counts_for_schedule"]
    seal("Protect and exercise")
    invoke("backup_plan", library, "hold", "--name", fresh, "--reason", "Final record")
    # A legacy writer that bypassed the application cannot silently change the archive.
    # Alter a synthetic training value and return it exactly to its previous state.
    from ops.models import Workspace

    training = Workspace.objects.get(training=True)
    Workspace.objects.filter(pk=training.pk).update(address="After the exercise")
    seal("Business inventory mismatch")
    Workspace.objects.filter(pk=training.pk).update(address=training.address)
    result = seal()
    assert result["state"] == "sealed" and result["ticket"] == pause["ticket"]
    assert request.get("/api/session/").status_code == 503
    history = InstanceEvent.objects.get(state="sealed").basis
    assert history["snapshot"]["verified"] == certification["verified"]
    assert len(history["receipts"]) == 2
    status = invoke("departure", "status")
    assert status["state"] == "sealed"
    invoke(
        "departure", "resume", "--confirm", plan["confirm"], "--evidence", "Stale", reject="latest"
    )
    invoke(
        "departure",
        "resume",
        "--confirm",
        status["confirm"],
        "--evidence",
        "Approved drill reopening",
    )
    assert request.get("/api/health/").status_code == 200
