# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit, reversible service withdrawal. Never delete retained business data."""

import hashlib
import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import psycopg
from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connection, transaction
from django.db.models import Count, Max
from django.utils import timezone

from ops.handover.models import OfficeLink
from ops.models import Audit, Charge, InstanceEvent, Invitation, Shipment, Stage, Workspace
from ops.operator_hooks import pending_transmissions
from ops.portal.models import ClientInvite
from scripts.read_handback import verify

from . import archive, gate, library, proof
from .library import fingerprint, require


def current():
    last = InstanceEvent.objects.order_by("-pk").first()
    offices = {
        w["id"]: w
        for w in Workspace.objects.order_by("pk").values(
            "id", "name", "training", "version", "sequence"
        )
    }
    for key, qs in (
        ("open_shipments", Shipment.objects.exclude(stage__in=(Stage.CLOSED, Stage.CANCELLED))),
        ("open_receivables", Charge.objects.filter(direction="AR", state="invoiced")),
        ("open_payables", Charge.objects.filter(direction="AP", state="invoiced")),
        ("estimates", Charge.objects.filter(state="estimated")),
    ):
        counts = dict(qs.values_list("workspace_id").order_by().annotate(n=Count("pk")))
        for pk, w in offices.items():
            w[key] = counts.get(pk, 0)
    recent = dict(Audit.objects.order_by().values_list("workspace_id").annotate(last=Max("pk")))
    for pk, w in offices.items():
        w.update(last_audit=recent.get(pk, 0), handback=None)
    if last and last.state == "paused":
        events = Audit.objects.filter(
            action__in=("handback_ready", "handback_failed"), created_at__gte=last.created_at
        ).order_by("pk")
        for x in events.iterator():
            item = offices[x.workspace_id]
            if x.action == "handback_ready":
                item["handback"] = {**x.changes, "event": x.pk}
            elif item["handback"] and x.changes["ticket"] == item["handback"]["ticket"]:
                item["handback"] = None
    now = timezone.now()
    result = dict(
        state=last.state if last else "active",
        event=last.pk if last else 0,
        ticket=str(last.ticket) if last else None,
        workspaces=list(offices.values()),
        in_transit=pending_transmissions(),
        temporary=dict(
            sessions=Session.objects.count(),
            employee_invites=Invitation.objects.filter(used_at=None, expires_at__gt=now).count(),
            portal_invites=ClientInvite.objects.filter(expires_at__gt=now).count(),
            agency_invites=OfficeLink.objects.filter(state="invited", claim_by__gt=now).count(),
        ),
    )
    identity = (
        "transient"
        if connection.vendor == "sqlite" and connection.is_in_memory_db()
        else library.source()
    )
    result["confirm"] = fingerprint([identity, result])
    return result


def invalidate():
    now = timezone.now()
    Session.objects.all().delete()
    Invitation.objects.filter(used_at=None, expires_at__gt=now).update(expires_at=now)
    ClientInvite.objects.filter(expires_at__gt=now).update(expires_at=now)
    OfficeLink.objects.filter(state="invited", claim_by__gt=now).update(claim_by=now)


def acceptances(path, offices):
    required = {w["id"]: w for w in offices if not w["training"]}
    records = json.loads(path.read_text(encoding="utf-8"))
    require(
        isinstance(records, list) and len(records) == len(required),
        "Provide one receipt per non-training workspace.",
    )
    checked = []
    for item in records:
        require(
            isinstance(item, dict) and set(item) == {"workspace", "file", "sha256", "receipt"},
            "Use workspace, file, sha256 and receipt for each acceptance.",
        )
        pk = item["workspace"]
        require(type(pk) is int and pk in required, "Repeated or unknown workspace receipt.")
        office = required.pop(pk)
        issued = office["handback"]
        require(
            issued
            and issued["event"] == office["last_audit"]
            and issued["sha256"] == item["sha256"],
            "Match the latest handback since this pause.",
        )
        note = item["receipt"]
        require(
            isinstance(note, str) and 1 <= len(note.strip()) <= 300,
            "Missing recipient acknowledgment.",
        )
        source = path.parent / item["file"]
        library.private(source)
        with source.open("rb") as stream:
            require(
                hashlib.file_digest(stream, "sha256").hexdigest() == item["sha256"],
                "Return file differs.",
            )
            stream.seek(0)
            with ZipFile(stream) as z:
                record = verify(z)
        require(
            record["ticket"] == issued["ticket"] and record["workspace"]["id"] == pk,
            "Receipt and exported workspace differ.",
        )
        checked.append(
            dict(
                workspace=pk, ticket=issued["ticket"], sha256=issued["sha256"], receipt=note.strip()
            )
        )
    return checked


def snapshot(repository, name, sha256):
    with library.opened(repository.absolute()) as plan:
        member = plan.item(name)
        require(name and member.sha256 == sha256, "Confirm the exact backup digest.")
        require(
            member.held and member.exercised,
            "Protect and exercise this exact backup before sealing.",
        )
        path = plan.check(member, full=True)
        content = archive.metadata(path)["inventory"]
        if connection.vendor == "postgresql":
            with psycopg.connect(**connection.get_connection_params()) as db:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                current = proof.inventory(db, True, legacy=content["format"] == 1)
        else:
            current = archive.sqlite_proof(
                Path(connection.settings_dict["NAME"]).absolute(), legacy=content["format"] == 1
            )
        proof.compare(current, content)
        return dict(
            repository=plan.policy["id"],
            name=name,
            sha256=member.sha256,
            verified=current["sha256"],
            exercised=member.exercised.isoformat(),
            created=member.created.isoformat(),
        )


@transaction.atomic
def change(action, confirm, evidence, **kwargs):
    gate.lock(transition=True)
    plan = current()
    require(plan["confirm"] == confirm, "Review the latest departure status and confirmation.")
    require(
        1 <= len(evidence.strip()) <= 300,
        "Provide an authorization reference up to 300 characters.",
    )
    state = plan["state"]
    require(plan["workspaces"], "Initialize an organization first.")
    basis = dict(scope=plan, sandbox=bool(settings.SANDBOX))
    if action == "pause":
        require(state == "active", "Only an active instance can be paused.")
        require(not plan["in_transit"], "Finish outstanding exchanges before pausing.")
        ticket = uuid4()
        invalidate()
        target = "paused"
    elif action == "seal":
        require(state == "paused", "Pause before sealing.")
        ticket = plan["ticket"]
        basis["receipts"] = acceptances(kwargs["receipts"], plan["workspaces"])
        basis["snapshot"] = snapshot(kwargs["repository"], kwargs["archive"], kwargs["sha256"])
        target = "sealed"
    else:
        require(
            action == "resume" and state in ("paused", "sealed"),
            "Only an offline instance can resume.",
        )
        ticket = plan["ticket"]
        invalidate()
        target = "active"
    record = InstanceEvent.objects.create(
        state=target, ticket=ticket, evidence=evidence.strip(), basis=basis
    )
    return dict(
        event=record.pk,
        ticket=str(record.ticket),
        state=record.state,
        at=record.created_at.isoformat(),
    )
