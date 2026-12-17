# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only the public transfer status crosses an office boundary. Each duty stays local."""

from collections import defaultdict
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..foundation.fingerprints import digest
from ..foundation.models import Workspace
from ..foundation.roles import LEADS, OPERATIONS
from .catalog import EXCHANGE, catalogue
from .ledger import Clock, current
from .roster import roster, serving
from .sources import Work


def affected(ws, changes, events):
    from ..handover.mailbox import visible
    from ..handover.models import ExchangeFile

    groups = defaultdict(set)
    for cls, rows in changes.items():
        if cls._meta.model_name in ("officelink", "officetransfer", "handover", "dossier"):
            groups[cls._meta.model_name].update(rows)
    for event in events:
        if event.resource in ("officelink", "officetransfer", "handover", "dossier"):
            groups[event.resource].add(event.target)
    by_office = defaultdict(set)
    if not groups:
        return by_office
    rows = visible(ws)
    ids = groups["officetransfer"]
    if links := groups["officelink"]:
        ids.update(rows.filter(link_id__in=links).values_list("pk", flat=True))
    if dossiers := groups["dossier"]:
        ids.update(
            ExchangeFile.objects.filter(issue__dossier_id__in=dossiers).values_list(
                "transfer_id", flat=True
            )
        )
    if deliveries := groups["handover"]:
        ids.update(
            ExchangeFile.objects.filter(issue_id__in=deliveries).values_list(
                "transfer_id", flat=True
            )
        )
    for pk, origin, destination, published, earlier in rows.filter(pk__in=ids).values_list(
        "pk", "workspace_id", "link__destination_id", "released", "previous_id"
    ):
        by_office[origin].add(pk)
        if earlier:
            by_office[origin].add(earlier)
        if destination and published:
            by_office[destination].add(pk)
            if earlier:
                by_office[destination].add(earlier)
    return by_office


def exchange_work(ws, targets):
    from ..handover.authority import status
    from ..handover.desk import work_rows

    rows = work_rows(ws)
    if all(ids is not None for ids in targets.values()):
        rows = rows.filter(pk__in=set().union(*targets.values()))
    else:
        rows = rows.filter(state__in=("draft", "sent", "returned", "accepted"))
    for x in rows.order_by("pk").iterator(chunk_size=200):
        out = x.workspace_id == ws.pk
        live = status(x.link) == "active"
        allowed = {}
        if out:
            if live and (
                x.state == "draft"
                or x.current
                and (x.state == "sent" or x.state == "returned" and not x.correcting)
            ):
                allowed["officetransfer"] = x.state
            if x.state == "accepted":
                if x.to_post:
                    allowed["receipttransfer"] = "pending"
                if x.to_check:
                    allowed["progresstransfer"] = "verify"
        elif x.current and live and x.released and x.link.destination_id == ws.pk:
            if x.state == "sent":
                allowed["arrivaltransfer"] = "pending"
            elif x.state == "accepted" and x.to_file:
                allowed["filetransfer"] = "verify"
        for key, stage in allowed.items():
            if key not in targets or targets[key] is not None and x.pk not in targets[key]:
                continue
            path = catalogue()[key].path.format(pk=x.pk)
            approval = stage == "draft"
            owner = x.author_id if out and stage in ("returned", "sent") else None
            yield Work(
                key,
                x.pk,
                x.number,
                stage,
                path,
                x.version,
                LEADS if approval else OPERATIONS,
                owner,
                None,
                review=not owner,
                excludes=(x.author_id,) if approval else (),
                waiting="等待接收机构回应|Waiting for receiving office" if stage == "sent" else "",
            )


def project_partner(operation, peers):
    """The existing grant lock serializes both sides. Never copy a draft,
    a customer or an employee's identity into another office's timeline.
    Only the digest of the consequences joins the originating operation.
    """
    if not peers:
        return False
    seals = []
    for ws in Workspace.objects.filter(pk__in=peers).order_by("pk"):
        targets = {k: peers[ws.pk] for k in ("officetransfer", *EXCHANGE)}
        with timezone.override(ZoneInfo(ws.time_zone)):
            people = serving(ws)
            duty = roster(ws, people, save=True)
            clock = Clock(
                ws,
                people,
                duty,
                operation.happened_at,
                uid=operation.uid,
                note="机构交接状态变更|Office transfer updated",
            )
            stamp = clock.sync(current(ws, targets), exchange_work(ws, targets))
            if stamp:
                seals.append(stamp)
    if seals:
        operation.context = {**operation.context, "exchange_duty_digest": digest(seals)}
    return bool(seals)
