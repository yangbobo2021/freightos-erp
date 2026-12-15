# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Capture one agency's records, verify them, and publish one non-overwriting file."""

import hashlib
import os
import shutil
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile, SpooledTemporaryFile
from uuid import uuid4
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from django.core.management.base import CommandError
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

from ops.facts.models import Original
from ops.facts.originals import read_bytes
from ops.models import Audit, Membership, Role, Workspace
from scripts.read_handback import VERSION, verify

from . import gate
from .archive import digest
from .proof import ORIGINALS, encode
from .records import OMIT, datasets


def original(z, model, row, column, totals):
    data = row[column]
    if model == "original" and row["disposed_at"] is None:
        try:
            data = read_bytes(Original(**row))
        except APIException as exc:
            raise CommandError(
                f"Original checksum or archive failed in {model} #{row['id']}."
            ) from exc
    if data is None:
        return
    checksum = hashlib.sha256(data).hexdigest()
    if ORIGINALS.get("ops_" + model) == column:
        field = (
            "sha256"
            if model == "original"
            else "source_hash"
            if column == "original"
            else "checksum"
        )
        if (column != "original" or not row.get("portal_id")) and row.get(field) != checksum:
            raise CommandError(f"Original checksum differs in {model} #{row['id']}.")
    path = f"originals/{model}/{row['id']}/{column}.bin"
    z.writestr(path, bytes(data))
    row[column] = {"path": path, "sha256": checksum, "bytes": len(data)}
    totals["bytes"] += len(data)
    totals["files"] += 1


def table(z, name, fields, rows, totals):
    binary = [key for key, meta in fields.items() if meta["type"] == "BinaryField"]
    checksum = hashlib.sha256()
    count = 0
    with SpooledTemporaryFile(max_size=2 * 1024 * 1024) as temp:
        for row in rows:
            for column in binary:
                original(z, name, row, column, totals)
            for key, item in row.items():
                if isinstance(item, Decimal):
                    row[key] = format(item, "f")
            line = encode(row) + b"\n"
            checksum.update(line)
            temp.write(line)
            count += 1
        temp.seek(0)
        with z.open(f"records/{name}.jsonl", "w", force_zip64=True) as dest:
            shutil.copyfileobj(temp, dest)
    totals["rows"] += count
    return {"fields": fields, "rows": count, "sha256": checksum.hexdigest()}


def authority(workspace, name, admin, evidence):
    if not 1 <= len(evidence.strip()) <= 300:
        raise CommandError(
            "Supply the authorization reference in --evidence (1 to 300 characters)."
        )
    ws = Workspace.objects.select_for_update().filter(pk=workspace, name=name).first()
    if (
        ws is None
        or not Membership.objects.filter(
            pk=admin, workspace=ws, role=Role.ADMIN, active=True, user__is_active=True
        ).exists()
    ):
        raise CommandError("Check the exact workspace name, ID and active local administrator.")
    return ws


def journal(ws, action, **data):
    # No logged-in user on a management command. Never attribute host operations to the member.
    return Audit.objects.create(
        workspace=ws,
        user=None,
        action=action,
        resource="workspace",
        target=ws.pk,
        label=ws.name,
        changes=data,
    )


def build(file, workspace, name, admin, evidence):
    gate.lock()
    if gate.state() == "sealed":
        raise CommandError("A sealed instance must be resumed before another handback.")
    ws = authority(workspace, name, admin, evidence)
    ticket = str(uuid4())
    event = journal(ws, "handback", ticket=ticket, member=admin, evidence=evidence.strip())
    report = {
        "format": VERSION,
        "workspace": {
            "id": ws.pk,
            "name": ws.name,
            "time_zone": ws.time_zone,
            "training": ws.training,
        },
        "ticket": ticket,
        "audit": event.pk,
        "as_of": timezone.now().isoformat(),
        "encoding": "UTF-8 JSON Lines, decimal strings, ISO 8601, UTC timestamps",
        "omitted": sorted(OMIT | {"auth", "sessions", "Workspace.parent", "OfficeLink.code"}),
        "shared": "Only local views of office links and transfers, including their published history.",
        "counts": {"rows": 0, "bytes": 0, "files": 0},
        "tables": {},
    }
    with ZipFile(file, "w", compression=ZIP_DEFLATED, compresslevel=5, allowZip64=True) as z:
        for key, fields, rows in datasets(ws):
            report["tables"][key] = table(z, key, fields, rows, report["counts"])
        z.writestr("manifest.json", encode(report) + b"\n")
    file.flush()
    os.fsync(file.fileno())
    file.seek(0)
    with ZipFile(file) as z:
        verify(z)
    checksum = digest(Path(file.name))
    journal(ws, "handback_ready", ticket=ticket, sha256=checksum, **report["counts"])
    return ws, report, checksum


def publish(path, **options):
    if connection.in_atomic_block:
        raise CommandError("A handback needs its own database transaction.")
    if path.suffix.lower() != ".zip" or not path.parent.is_dir() or os.path.lexists(path):
        raise CommandError("Use a new .zip file inside an existing restricted directory.")
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".office-", suffix=".tmp") as file:
            with transaction.atomic(durable=True):
                if connection.vendor == "postgresql":
                    with connection.cursor() as cur:
                        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                ws, report, checksum = build(file, **options)
            # A completed audit is committed before any recipient can see the target.
            # Link creation cannot replace a file even if another writer won the race.
            try:
                os.link(file.name, path)
            except OSError:
                journal(ws, "handback_failed", ticket=report["ticket"])
                raise
            return report, checksum
    except (OSError, BadZipFile, ValueError) as error:
        raise CommandError(f"Handback creation or verification failed: {error}") from error
