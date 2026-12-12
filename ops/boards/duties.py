# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Business-controlled tasks can only close at the operation that resolves the issue."""

from django.utils import timezone

from ..access import next_number, record_event, revise
from ..models import Task


def live(req, path, source):
    return Task.objects.filter(
        workspace=req.workspace, managed=True, work_link=path, source=source, completed_at=None
    )


def request_action(
    req, path, source, title, notes="", *, owner=None, shipment=None, due=None, urgent=True
):
    current = live(req, path, source).first()
    if current:
        return current
    item = Task.objects.create(
        workspace=req.workspace,
        number=next_number(req.workspace, "T"),
        shipment=shipment,
        owner=owner if owner and owner.active else None,
        title=title[:150],
        notes=notes[:1000],
        due_on=due or timezone.localdate(),
        priority="high" if urgent else "normal",
        source=source,
        managed=True,
        work_link=path,
    )
    record_event(req, item, "work_required", source=source, link=path, owner=item.owner_id)
    return item


def resolve_action(req, path, source, resolution):
    for item in live(req, path, source):
        revise(item, completed_at=timezone.now(), resolution=resolution[:300])
        record_event(req, item, "resolved", link=path, resolution=item.resolution)
