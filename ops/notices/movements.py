# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify a source line against the existing ocean board. No inference writes a milestone."""

from hmac import compare_digest
from urllib.parse import urlencode

from django.core.signing import Signer
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import OPERATIONS, Conflict, record_event, require, revise
from ..boards.base import resolve
from ..boards.forms import validate
from ..models import Stage, Task
from ..sea import progress
from ..sea.loads import live_units
from ..sea.models import VoyageEvent
from ..transport import validate_step, verify_day
from . import intake, reading, review, vessel
from .models import CarrierCall


class Selection(serializers.Serializer):
    booking = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    revision = serializers.IntegerField(min_value=1)
    index = serializers.IntegerField(min_value=0, max_value=vessel.MAX_ROWS - 1)
    reporter = serializers.CharField(max_length=150)
    evidence = serializers.CharField(max_length=300)
    more = serializers.BooleanField(default=False)


def signature(digest):
    return Signer(salt="portfold.carrier.actual").signature(digest)


def shipment(job, change):
    return dict(
        id=job.pk,
        version=job.version,
        number=job.number,
        house=job.hbl,
        stage=job.stage,
        customer=job.customer_name,
        path=f"/shipments/{job.pk}",
        change=change,
    )


def prepare(req, item):
    require(req, OPERATIONS)
    if item.mode != "ocean":
        raise ValidationError("请先核对来件的运输方式。")
    intake.ensure_source(item)
    form = Selection(data=req.data)
    form.is_valid(raise_exception=True)
    if set(req.data) - set(form.fields) - {"checked", "signature"}:
        raise ValidationError("请从原文选择实船回执。")
    data = form.validated_data
    info = vessel.suggestion(item, reading.inspect(item.sections, item.mode))
    if not info or info["problem"] or not info["booking"] or data["index"] >= len(info["rows"]):
        raise ValidationError("请从原文选择实船回执。")
    selected = info["rows"][data["index"]]
    choice = info["booking"]
    if selected["problem"] or not selected["instant"]:
        raise ValidationError("请从原文选择实船回执。")
    if choice["id"] != data["booking"] or choice["version"] != data["revision"]:
        raise Conflict("通知、选择或受影响的业务已变化，请重新核对。")
    stage = selected["stage"]
    board = resolve(req, "ocean-bookings")
    r = board.obj(data["booking"])
    command = board.action("sailed" if stage == Stage.DEPARTED else "arrived", r)
    board.action("post-progress", r)
    # The milestone may be visible outside operations. Only include an internal locator.
    fields = validate(
        command.inputs(board, r),
        req,
        r,
        dict(
            at=selected["instant"],
            source=data["reporter"],
            evidence=f"{item.number} · {item.checksum[:16]}",
        ),
    )
    moves, left, basis = progress.derive(board, r, stage, fields)
    pending = VoyageEvent(workspace=req.workspace, booking=r, stage=stage, **fields)
    for move in moves:
        day = timezone.localdate(move.at)
        validate_step(move.job, move.stage, day, pending_call=pending)
        verify_day(move.job, day, move.stage)
    units = []
    if stage == Stage.ARRIVED and r.state not in progress.PROOF_ONLY:
        units = [
            dict(code=u.code, path=f"/work/sea-units/{u.pk}")
            for u in live_units(r).filter(state="aboard").order_by("pk")
        ]
    jobs = [shipment(m.job, True) for m in moves] + [shipment(j, False) for j, _ in left]
    plan = review.compress(
        dict(
            notice=item.number,
            revision=item.version,
            checksum=item.checksum,
            booking=choice,
            line=selected,
            zone=info["zone"],
            port=fields["port"],
            source=fields["source"],
            evidence=data["evidence"],
            jobs=jobs,
            units=units,
            more=data["more"],
        )
    )
    digest = review.checksum(
        [
            req.workspace.pk,
            req.member.pk,
            req.member.version,
            req.member.role,
            item.pk,
            review.checksum(item.sections),
            str(timezone.localdate()),
            basis,
            plan,
        ]
    )
    return board, r, stage, fields, moves, left, plan, digest


def check(req, item):
    *_, plan, digest = prepare(req, item)
    return dict(proposal=plan, signature=signature(digest))


def confirm(req, item):
    try:
        board, r, stage, fields, moves, left, plan, digest = prepare(req, item)
    except ValidationError as exc:
        raise Conflict("通知、选择或受影响的业务已变化，请重新核对。") from exc
    token = req.data.get("signature")
    if (
        req.data.get("checked") is not True
        or not isinstance(token, str)
        or not token.isascii()
        or not compare_digest(token, signature(digest))
    ):
        raise Conflict("通知、选择或受影响的业务已变化，请重新核对。")
    prior = r.version
    event, tasks = progress.post(board, r, stage, fields, moves, left, plan["evidence"])
    r.refresh_from_db()
    if r.version == prior:
        revise(r)
    saved = CarrierCall.objects.create(
        workspace=req.workspace,
        notice=item,
        actor=req.member,
        event=event,
        plan=plan,
        digest=digest,
        tasks=tasks,
    )
    record_event(
        req,
        r,
        "post-progress",
        r.number,
        summary=dict(
            action=["登记整票节点", "Post shipment milestones"],
            evidence=fields["evidence"],
            version=r.version,
        ),
    )
    revise(item, state="open" if plan["more"] else "posted", reason=plan["evidence"])
    record_event(
        req,
        item,
        "confirm-call",
        target_number=r.number,
        call=saved.pk,
        event_id=event.pk,
        stage=stage,
        digest=digest,
        updated=[m.job.pk for m in moves],
        tasks=tasks,
    )
    return dict(id=item.pk, version=item.version, state=item.state, call=saved.pk, event=event.pk)


def analysis(event):
    departure = event.stage == Stage.DEPARTED
    day = timezone.localdate(event.at)
    return "/performance?" + urlencode(
        dict(
            report="sailings",
            by="departure" if departure else "arrival",
            metric="dep_recorded" if departure else "arr_recorded",
            from_on=day,
            through=day,
            q=event.booking.number,
        )
    )


def history(req, item):
    if item.mode != "ocean" or not item.changes:
        return []
    require(req, OPERATIONS)
    rows = list(
        item.calls.filter(
            workspace=req.workspace,
            event__workspace=req.workspace,
            event__booking__workspace=req.workspace,
        )
        .select_related("event__booking", "actor__user")
        .order_by("-pk")
    )
    ids = {pk for row in rows for pk in row.tasks}
    tasks = Task.objects.filter(workspace=req.workspace, managed=True, source="discharge").in_bulk(
        ids
    )
    return [
        dict(
            id=row.pk,
            plan=row.plan,
            actor=row.actor.user.username,
            at=row.created_at,
            event=row.event_id,
            actual=row.event.at,
            analysis=analysis(row.event),
            tasks=[
                dict(id=t.pk, number=t.number, path=t.work_link, done=t.completed_at, due=t.due_on)
                for pk in row.tasks
                if (t := tasks.get(pk))
            ],
        )
        for row in rows
    ]
