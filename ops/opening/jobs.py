# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check counts against the prior register and resume under normal shipment controls."""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from ..access import Conflict, next_number, record_event
from ..freight import CargoSerializer, LegSerializer, handoff
from ..localization import message as localized
from ..models import Stage, Task
from ..transport import ConsolSerializer, ContainerSerializer, ShipmentSerializer, record_stage
from ..workflow import trigger
from .intake import controls
from .models import OpeningOrigin
from .planning import SHIPMENT_FIELDS, Plan, reason
from .reservations import release as release
from .reservations import reserve as reserve
from .reservations import verify
from .sheets import tables
from .sheets import template as template

KIND = "shipments"
CONTROL_FIELDS = ("jobs", "masters", "boxes", "packages", "weight")


def measures(rows):
    return dict(
        jobs=len(rows),
        masters=len({r["master"]["row"] for r in rows if r["master"]}),
        boxes=sum(len(r["boxes"]) for r in rows),
        packages=sum(r.get("packages", 0) for r in rows),
        weight=format(sum((Decimal(r.get("weight", 0)) for r in rows), Decimal("0")), ".3f"),
        missing=sum(1 for r in rows if not r.get("weight") or not r.get("packages")),
        unassigned=sum(1 for r in rows if not r.get("owner")),
        events=sum(len(r["events"]) for r in rows),
        cargo=sum(len(r["cargo"]) for r in rows),
        legs=sum(len(r["legs"]) for r in rows),
        followups=sum(1 for r in rows if r.get("followup")),
    )


def analyze(request, details, name, blob, own=None):
    raw = tables(name, blob)
    rows, issues = Plan(request, details, raw, own).run()
    groups = defaultdict(list)
    for row in rows:
        groups[row["mode"], row["direction"]].append(row)
    totals = [
        dict(mode=mode, direction=direction, **measures(batch))
        for (mode, direction), batch in sorted(groups.items())
    ]
    return (
        rows,
        issues,
        dict(
            count=len(raw["jobs"]),
            totals=totals,
            zone=request.workspace.time_zone,
            **measures(rows),
        ),
    )


def control_totals(raw, summary):
    return controls(
        raw,
        {k: str(summary[k]) for k in CONTROL_FIELDS},
        localized("请按原台账核对单票数、新主单数、柜数、总件数和总毛重。"),
    )


def create(request, serializer, data, batch, source, prefix=""):
    form = serializer(data=data, context={"request": request})
    form.is_valid(raise_exception=True)
    ws = request.workspace
    number = {"number": next_number(ws, prefix)} if prefix else {}
    result = form.save(workspace=ws, **number)
    record_event(
        request, result, "create", getattr(result, "code", ""), batch=batch.number, row=source
    )
    return result


def continue_job(request, batch, row, masters):
    data = {k: row[k] for k in SHIPMENT_FIELDS | {"customer", "owner"} if k in row}
    if legacy := row["master"]:
        ref = legacy["row"]
        if ref not in masters:
            masters[ref] = create(request, ConsolSerializer, legacy, batch, ref, "M")
        data["consol"] = masters[ref].pk
    elif existing := row["existing"]:
        data["consol"] = existing["id"]
    job = create(request, ShipmentSerializer, data, batch, row["row"], "S")
    legs = []
    for sheet, serializer in (
        ("boxes", ContainerSerializer),
        ("cargo", CargoSerializer),
        ("legs", LegSerializer),
    ):
        for item in row[sheet]:
            created = create(request, serializer, dict(item, shipment=job.pk), batch, item["row"])
            if sheet == "legs":
                created.shipment = job
                legs.append((created, item))
    last_date = batch.cutoff
    for event in row["events"]:
        target = event["stage"]
        last_date = date.fromisoformat(event["occurred_on"])
        record_stage(request, job, target, last_date, event["evidence"], historical=True)
        if target == Stage.DEPARTED:
            for leg, segment in legs:
                for action, field, proof in (
                    ("depart", "departed_at", "dispatch_evidence"),
                    ("arrive", "arrived_at", "arrival_evidence"),
                ):
                    if segment.get(field):
                        handoff(
                            request,
                            leg,
                            action,
                            datetime.fromisoformat(segment[field]),
                            segment[proof],
                        )
    if job.stage != row["stage"]:
        raise Conflict("复核结果已变化，请退回并重新预检。")
    # Old milestones record facts, not fresh instructions to issue new work.
    trigger(request, job, last_date)
    followup = None
    if row.get("followup"):
        followup = Task.objects.create(
            workspace=request.workspace,
            shipment=job,
            number=next_number(request.workspace, "T"),
            owner=job.owner,
            title=row["followup"],
            due_on=date.fromisoformat(row["due_on"]),
            source="opening",
        )
        record_event(
            request, followup, "create", batch=batch.number, shipment=job.number, row=row["row"]
        )
    OpeningOrigin.objects.create(
        workspace=request.workspace,
        batch=batch,
        row=row["row"],
        external=row["external"],
        shipment=job,
        master=job.consol,
        followup=followup,
        opened_on=date.fromisoformat(row["opened_on"]),
    )
    record_event(
        request,
        job,
        "takeover",
        batch=batch.number,
        row=row["row"],
        stage=job.stage,
        opened_on=row["opened_on"],
        cutoff=batch.cutoff,
        events=len(row["events"]),
        followup=followup.number if followup else "",
    )


def apply(request, batch):
    verify(request, batch)
    masters = {}
    for row in batch.rows:
        try:
            continue_job(request, batch, row, masters)
        except (ValidationError, Conflict) as error:
            raise Conflict(
                localized(
                    "单票表第 {0} 行未通过交接复核，本批未写入。{1}",
                    row["row"],
                    reason(error, "jobs"),
                )
            ) from error


def links(item):
    return {
        o.row: dict(
            shipment=o.shipment_id,
            number=o.shipment.number,
            stage=o.shipment.stage,
            version=o.shipment.version,
            master=o.master_id,
            master_number=o.master.number if o.master_id else "",
            followup=o.followup_id,
            task=o.followup.number if o.followup_id else "",
            completed=bool(o.followup_id and o.followup.completed_at),
        )
        for o in item.origins.filter(workspace_id=item.workspace_id).select_related(
            "shipment", "master", "followup"
        )
    }
