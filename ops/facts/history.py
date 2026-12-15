# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify operation and per-object chain before serving a retained version."""

from ..foundation.models import Audit
from .models import FactRevision
from .seals import event_seal, operation_seal, revision_seal


def versions(workspace, resource, target):
    return (
        FactRevision.objects.filter(workspace=workspace, resource=resource, target=target)
        .select_related("operation")
        .order_by("-ordinal")
    )


def delta(before, after):
    a, b = before or {}, after or {}
    return {
        key: [a.get(key), b.get(key)]
        for key in sorted(set(a) | set(b))
        if key not in a or key not in b or a[key] != b[key]
    }


def validate(row):
    if (
        row.operation.workspace_id != row.workspace_id
        or row.operation.seal != operation_seal(row.operation)
        or row.seal != revision_seal(row)
    ):
        return False
    match = FactRevision.objects.filter(
        workspace_id=row.workspace_id, resource=row.resource, target=row.target
    )
    if row.ordinal == 1:
        if row.previous:
            return False
    elif not match.filter(ordinal=row.ordinal - 1, seal=row.previous).exists():
        return False
    events = row.operation.events
    audits = Audit.objects.filter(
        workspace_id=row.workspace_id, trail__operation=row.operation
    ).in_bulk()
    return len(audits) == len(events) and all(
        e["id"] in audits and e["hash"] == event_seal(audits[e["id"]]) for e in events
    )
