# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review a batch from an immutable carrier notice before recording real receipts."""

from collections import defaultdict
from datetime import datetime
from hmac import compare_digest
from urllib.parse import urlencode

from django.core.signing import Signer
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, require, revise
from ..boards.base import resolve
from ..boards.forms import validate
from ..carriage import outturn, service
from ..models import Stage
from ..transport import validate_step, verify_day
from . import intake, podai, podmatch, podtext, review
from .models import ProofPosting

CHANGED = "通知、选择或受影响的业务已变化，请重新核对。"
WRONG = "请从本次来件选择一份可以核对的签收记录。"
LIMIT = 25


class Strict(s.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict) or set(data) - set(self.fields):
            raise ValidationError("提交内容包含不支持的字段。")
        return super().to_internal_value(data)


class Selection(Strict):
    row = s.CharField(max_length=40)
    order = s.IntegerField(min_value=1, max_value=2**63 - 1)
    revision = s.IntegerField(min_value=1)
    reading = s.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    edits = s.DictField(child=s.CharField(max_length=200), default=dict)
    reason = s.CharField(max_length=300, allow_blank=True, default="")


class Plan(Strict):
    items = Selection(many=True, min_length=1, max_length=LIMIT)
    evidence = s.CharField(max_length=300)
    more = s.BooleanField(default=False)
    checked = s.BooleanField(required=False)
    signature = s.CharField(required=False, max_length=100)


def signature(digest):
    return Signer(salt="portfold.carrier.receipts").signature(digest)


def ensure(req, item):
    require(req, intake.roles("pod"))
    if item.mode != "pod":
        raise ValidationError("请先核对来件的运输方式。")
    intake.ensure_source(item)


def history(req, item):
    posted = []
    entries = list(
        item.proofs.filter(
            workspace=req.workspace,
            event__workspace=req.workspace,
            event__order__workspace=req.workspace,
            event__order__shipment__workspace=req.workspace,
        )
        .select_related("event__actor__user", "event__order__shipment", "reading")
        .order_by("id")
    )
    currencies = defaultdict(list)
    if req.commercial and entries:
        from ..metrics.billflow import receivables

        jobs = {
            p.event.order.shipment_id for p in entries if p.decision["stage"] == Stage.DELIVERED
        }
        fees = receivables(req.workspace).filter(shipment_id__in=jobs)
        for pk, code in fees.values_list("shipment_id", "currency").order_by("currency").distinct():
            currencies[pk].append(code)
    for entry in entries:
        e = entry.event
        order = e.order
        signed = timezone.localdate(e.at)
        created = timezone.localdate(order.created_at)
        billing = []
        if entry.decision["stage"] == Stage.DELIVERED:
            for code in currencies[order.shipment_id]:
                detail = urlencode(
                    dict(
                        report="billflow",
                        by="deliver",
                        metric="proof_pending",
                        from_on=signed,
                        through=signed,
                        currency=code,
                        f_job=order.shipment_id,
                    )
                )
                billing.append(dict(currency=code, path="/analytics?" + detail))
        link = urlencode(
            dict(
                report="carriage",
                by="created_at",
                from_on=created,
                through=created,
                metric="receipts",
                f_job=order.shipment_id,
                q=order.number,
            )
        )
        posted.append(
            dict(
                id=entry.pk,
                row=entry.row,
                order=podmatch.card(e.order),
                receipt=e.receipt,
                person=e.person,
                pieces=e.pieces,
                at=e.at,
                actor=e.actor.user.username,
                recorded_at=entry.created_at,
                decision=entry.decision,
                engine=entry.reading.engine if entry.reading_id else "",
                analysis="/performance?" + link,
                billing=billing,
            )
        )
    return posted


def describe(req, item):
    rows, flags = podtext.inspect(item.sections)
    posted = history(req, item)
    recorded = {p["row"] for p in posted}
    for row in rows:
        row.update(recorded=row["key"] in recorded)
    podmatch.lookup(item, rows)
    return dict(rows=rows, posted=posted, flags=flags, enabled=podai.enabled(req), limit=LIMIT)


def select(req, item, items):
    all_rows, flags = podtext.inspect(item.sections)
    used = set(item.proofs.values_list("row", flat=True))
    available = {r["key"]: r for r in all_rows if r["key"] not in used}
    readings = {
        r.pk: r
        for r in item.proof_readings.filter(
            workspace=req.workspace,
            author=req.member,
            revision=item.version,
            pk__in=[v["reading"] for v in items if "reading" in v],
        )
    }
    selected = []
    for pick in items:
        row = available.pop(pick["row"], None)
        if row is None or row["issues"]:
            raise ValidationError(WRONG)
        if "reading" in pick:
            rec = readings.get(pick["reading"])
            if not rec or rec.row != row["key"] or rec.digest != podai.basis(item, row):
                raise Conflict(CHANGED)
            row = podai.merge(row, rec)
        selected.append(row)
    podmatch.lookup(item, selected)
    return selected, bool(available or "unread" in flags)


def checked(row, pick):
    match = row["match"]
    if row["issues"] or row["missing"] or row["problem"] or not match:
        raise ValidationError(WRONG)
    if (match["id"], match["version"]) != (pick["order"], pick["revision"]):
        raise Conflict(CHANGED)
    original = row["values"]
    edits = pick["edits"]
    if set(edits) - {"person", "at", "pieces"} or bool(edits) != bool(pick["reason"]):
        raise ValidationError("请核对更正内容并注明更正依据。")
    values = dict(original)
    for key, raw in edits.items():
        val = podtext.parse(key, raw)
        if val is None or val == original[key] or podtext.UNSAFE.search(raw):
            raise ValidationError("请核对更正内容并注明更正依据。")
        values[key] = val
    return values


def progress(order, at):
    job = order.shipment
    if order.purpose == "first":
        return ""
    if order.leg_id and job.legs.filter(sequence__gt=order.leg.sequence, void_reason="").exists():
        return ""
    stage = Stage.DELIVERED if order.purpose == "last" else Stage.ARRIVED
    day = timezone.localdate(at)
    if stage == Stage.DELIVERED:
        validate_step(job, stage, day, prospective=True)
    verify_day(job, day, stage)
    return stage


def event(item, board, order, values, before, unique):
    action = board.action("receive", order)
    raw = {k: values[k] for k in podtext.REQUIRED}
    # This locator can reach other parts of the job. Keep correspondence and review notes private.
    raw["evidence"] = f"{item.number} · {item.checksum[:16]}"
    fields = validate(action.inputs(board, order), board.req, order, raw)
    service.check_time(order, fields["at"])
    outturn.bind(order, fields)
    receipt = fields["receipt"]
    if (order.pk, receipt) in unique or order.history.filter(receipt=receipt).exists():
        raise ValidationError("请核对签收凭单，原委托不得重复入账。")
    unique.add((order.pk, receipt))
    after = before + fields["pieces"]
    remaining = order.basis["packages"] - after
    if remaining < 0:
        raise ValidationError("本次签收超出未交接件数。")
    stage = progress(order, fields["at"]) if not remaining else ""
    return fields, dict(before=before, after=after, remaining=remaining, stage=stage)


def prepare(req, item):
    ensure(req, item)
    form = Plan(data=req.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    picks = data["items"]
    selected, unreviewed = select(req, item, picks)
    reviewed = [(checked(r, p), r, p) for r, p in zip(selected, picks, strict=True)]
    reviewed.sort(key=lambda t: datetime.fromisoformat(t[0]["at"]))
    board = resolve(req, service.SLUG)
    orders, counts, basis = {}, {}, {}
    unique = set()
    entries, work = [], []
    for chosen, row, pick in reviewed:
        pk = pick["order"]
        if pk not in orders:
            order = orders[pk] = board.obj(pk)
            counts[pk] = order.received
            variance = outturn.case(order.shipment) if order.purpose == "last" else None
            basis[pk] = dict(
                terms=order.basis,
                variance=(variance.pk, variance.version, variance.state) if variance else None,
                leg=(order.leg_id, order.leg.version) if order.leg_id else None,
            )
        order = orders[pk]
        fields, change = event(item, board, order, chosen, counts[pk], unique)
        counts[pk] = change["after"]
        entry = dict(
            **change,
            row=row["key"],
            order=row["match"],
            **{k: chosen[k] for k in podtext.REQUIRED},
            original=row["values"],
            marks=row["marks"],
            reason=pick["reason"],
            edits=pick["edits"],
            reading=pick.get("reading"),
            evidence=data["evidence"],
        )
        entries.append(entry)
        work.append((order, fields))
    plan = review.compress(
        dict(
            notice=item.number,
            revision=item.version,
            checksum=item.checksum,
            evidence=data["evidence"],
            more=unreviewed or data["more"],
            unreviewed=unreviewed,
            entries=entries,
        )
    )
    digest = review.checksum(
        [
            req.workspace.pk,
            req.user.pk,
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
    return board, work, plan, digest


def preview(req, item):
    _, _, plan, digest = prepare(req, item)
    return dict(proposal=plan, signature=signature(digest))


def confirm(req, item):
    try:
        board, work, plan, digest = prepare(req, item)
    except ValidationError as err:
        raise Conflict(CHANGED) from err
    token = req.data.get("signature")
    if (
        req.data.get("checked") is not True
        or not isinstance(token, str)
        or not token.isascii()
        or not compare_digest(token, signature(digest))
    ):
        raise Conflict(CHANGED)
    posted = []
    for (order, fields), entry in zip(work, plan["entries"], strict=True):
        service.receive(board, order, fields)
        saved = order.history.get(receipt=fields["receipt"])
        link = ProofPosting.objects.create(
            workspace=req.workspace,
            notice=item,
            event=saved,
            row=entry["row"],
            reading_id=entry["reading"],
            decision=entry,
            digest=digest,
        )
        posted.append(link.pk)
        record_event(
            req,
            order,
            "receive",
            order.number,
            summary=dict(
                action=["登记签收", "Record receipt"],
                evidence=fields["evidence"],
                version=order.version,
                notice=item.pk,
                event=saved.pk,
                row=entry["row"],
                pieces=saved.pieces,
            ),
        )
    revise(item, state="open" if plan["more"] else "posted", reason=plan["evidence"])
    record_event(
        req,
        item,
        "confirm-pod",
        postings=posted,
        digest=digest,
        more=plan["more"],
        corrected=sum(bool(entry["edits"]) for entry in plan["entries"]),
    )
    return dict(id=item.pk, version=item.version, state=item.state, postings=posted)
