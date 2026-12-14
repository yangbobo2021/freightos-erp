# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Office-wide freeze and reopen. Scoped serializes writers on the workspace row."""

from itertools import batched

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import LEADS, Conflict, next_number, record_event, require, revise
from ..hubs.models import HubClearing, ProfitChange
from ..opening.models import OpeningBatch, OpeningReturn
from . import journal, lock
from .models import BillCredit, FreightBill, JournalPage, PeriodReview

PAGE = 160


class Submit(serializers.Serializer):
    operation = serializers.ChoiceField(choices=("close", "reopen"))
    through = serializers.DateField()
    target = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    digest = serializers.RegexField(r"^[a-f0-9]{64}$")
    reason = serializers.CharField(max_length=500)
    acknowledged = serializers.BooleanField(default=False)


class Decision(serializers.Serializer):
    decision = serializers.ChoiceField(choices=("approve", "reject", "withdraw"))
    digest = serializers.RegexField(r"^[a-f0-9]{64}$")
    comment = serializers.CharField(max_length=500)


def pending(ws):
    return PeriodReview.objects.filter(workspace=ws, state="pending").first()


def revision(ws):
    return (
        PeriodReview.objects.filter(workspace=ws, state="approved")
        .order_by("-id")
        .values_list("pk", flat=True)
        .first()
    )


def blockers(ws, through):
    review = FreightBill.objects.filter(workspace=ws, state="review", issue_on__lte=through)
    credit = BillCredit.objects.filter(workspace=ws, state="pending", issued_on__lte=through)
    bills = [
        dict(bill=x.pk, number=x.number, party=x.party, day=x.issue_on, event="invoice")
        for x in review.order_by("issue_on", "pk")[:5]
    ]
    credits = [
        dict(bill=x.bill_id, number=x.number, party=x.bill.party, day=x.issued_on, event="credit")
        for x in credit.select_related("bill").order_by("issued_on", "pk")[:5]
    ]
    imports = OpeningBatch.objects.filter(
        workspace=ws, kind="balances", cutoff__lte=through, state="pending"
    )
    corrections = OpeningReturn.objects.filter(
        workspace=ws, state="pending", effective_on__lte=through
    )
    opening = [
        dict(
            opening=x["id"],
            bill=None,
            number=x["number"],
            party=x["system"],
            day=x["cutoff"],
            event="opening",
        )
        for x in imports.order_by("cutoff", "pk").values("id", "number", "system", "cutoff")[:5]
    ]
    returns = [
        dict(
            opening=x["line__batch_id"],
            bill=None,
            number=x["number"],
            party=x["line__batch__system"],
            day=x["effective_on"],
            event="opening_return",
        )
        for x in corrections.order_by("effective_on", "pk").values(
            "line__batch_id", "number", "line__batch__system", "effective_on"
        )[:5]
    ]
    gateways = []
    count = review.count() + credit.count() + imports.count() + corrections.count()
    for kind in (HubClearing, ProfitChange):
        planned = kind.objects.filter(
            workspace=ws, state="review", billing__on__lte=through.isoformat()
        )
        count += planned.count()
        for entry in planned.order_by("billing__on", "pk")[:5]:
            gateways.append(
                dict(
                    gateway=entry.pk if kind is HubClearing else entry.clearing_id,
                    number=entry.number,
                    party=entry.report["client"],
                    day=entry.billing["on"],
                    event="gateway",
                    bill=None,
                )
            )
    items = bills + credits + opening + returns + gateways
    for item in items:
        if "gateway" in item:
            item["to"] = f"/work/hub-clearing/{item['gateway']}"
        elif "opening" in item:
            item["to"] = f"/opening-balances/{item['opening']}"
        else:
            item["to"] = f"/bills/{item['bill']}"
    return dict(count=count, items=items)


def require_clear(ws, through):
    if blockers(ws, through)["count"]:
        raise Conflict("截止日内仍有待复核的账单、期初往来或更正，请先处理。")


def window(previous, through):
    if through > timezone.localdate() or through.year < 1900:
        raise ValidationError("请核对截止业务日，不可选未来日期。")
    if previous and previous.through >= through:
        raise Conflict("该日期已锁账，请核对上期截止日。")


def report(ws, previous, through, *, accept=None, save=None):
    register = journal.Register(ws, previous, through, revision(ws))
    after = previous.through if previous else None
    for n, chunk in enumerate(batched(journal.vouchers(ws, after, through), PAGE), 1):
        for row in chunk:
            register.record(row)
            if accept:
                accept(row)
        if save:
            JournalPage.objects.create(workspace=ws, period=save, sequence=n, rows=chunk)
    return register.finish()


def pages(period):
    owner = period.target if period.operation == "reopen" else period
    q = JournalPage.objects.filter(workspace_id=period.workspace_id, period=owner).order_by(
        "sequence"
    )
    for page in q.values_list("rows", flat=True).iterator(chunk_size=8):
        yield from page


def verify(ws, period, accept=None):
    # Check stored records independently of the current live sources, even after a reopen.
    register = journal.Register(ws, period.previous, period.through, period.summary["revision"])
    for v in pages(period):
        register.record(v)
        if accept:
            accept(v)
    if register.finish() != period.summary or period.digest != period.summary["digest"]:
        raise Conflict("账期明细与复核版本不一致，请核实归档记录。")


def submit(req):
    form = Submit(data=req.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    ws = req.workspace
    if pending(ws):
        raise Conflict("本机构已有待复核的账期申请。")
    previous = lock.active(ws).select_related("previous").first()
    through = d["through"]
    target = None
    if d["operation"] == "close":
        if "target" in d:
            raise ValidationError("锁账不接受重开目标。")
        window(previous, through)
        require_clear(ws, through)
    else:
        if (
            not previous
            or previous.pk != d.get("target")
            or previous.through != through
            or previous.digest != d["digest"]
        ):
            raise Conflict("只能重开最近仍生效的账期，请刷新。")
        target, previous = previous, previous.previous
        verify(ws, target)
    row = PeriodReview.objects.create(
        workspace=ws,
        number=next_number(ws, "FP"),
        operation=d["operation"],
        through=through,
        reason=d["reason"],
        applicant=req.member,
        previous=previous,
        target=target,
        digest=d["digest"],
        summary=target.summary if target else {},
        acknowledged=d["acknowledged"] if not target else False,
    )
    if not target:
        snapshot = report(ws, previous, through, save=row)
        if snapshot["digest"] != row.digest:
            raise Conflict("期间数据已变化，请重新核对业务账。")
        if snapshot["inferred"] and not row.acknowledged:
            raise ValidationError("账期内有推定日期，请先核实并确认。")
        row.summary = snapshot
        row.save(update_fields=["summary"])
    record_event(
        req,
        row,
        "request_" + row.operation,
        digest=row.digest,
        through=through,
        after=row.summary["after"],
        target=target.number if target else None,
        reason=row.reason,
        acknowledged=row.acknowledged,
    )
    return row


def approve(req, row):
    ws = req.workspace
    active = lock.active(ws).first()
    if row.operation == "close":
        if row.previous_id != (active.pk if active else None):
            raise Conflict()
        window(active, row.through)
        require_clear(ws, row.through)
        if report(ws, active, row.through) != row.summary:
            raise Conflict("期间数据已变化，请退回或撤回后重新申请。")
    elif not active or active.pk != row.target_id or active.digest != row.digest:
        raise Conflict("只能重开最近仍生效的账期，请刷新。")
    verify(ws, row)


def decide(req, row):
    form = Decision(data=req.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    if row.state != "pending" or d["digest"] != row.digest:
        raise Conflict()
    action = d["decision"]
    if action == "withdraw":
        if row.applicant_id != req.member.pk:
            raise PermissionDenied("请由原申请人撤回账期申请。")
    else:
        require(req, LEADS)
        if row.applicant.user_id == req.user.pk:
            raise PermissionDenied("账期申请必须由另一位主管复核。")
        if action == "approve":
            approve(req, row)
    state = {"approve": "approved", "withdraw": "withdrawn", "reject": "rejected"}[action]
    revise(row, state=state, reviewed_at=timezone.now(), reviewer=req.member, decision=d["comment"])
    record_event(
        req,
        row,
        row.operation + "_" + state,
        through=row.through,
        after=row.summary["after"],
        digest=row.digest,
        comment=row.decision,
        target=row.target_id,
    )
