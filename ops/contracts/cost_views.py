# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit financial review of a signed supplier group. Never issue or pay the bill here."""

from decimal import Decimal

from django.core import signing
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    COMMERCIAL,
    FINANCE,
    Conflict,
    Scoped,
    next_number,
    record_event,
    require,
    revise,
    scoped,
)
from ..boards.freight import canonical_digest, ensure
from ..finance import ChargeSerializer
from ..models import Charge
from ..report_read import consistent_read
from . import procurement
from .allocation import LIFETIME, actor
from .models import AllocationPlan, ProcurementCheck, ProcurementLine

SALT = "procurement.v1"


class Decision(serializers.Serializer):
    ticket = serializers.CharField(max_length=4096)
    action = serializers.ChoiceField(choices=("link", "estimate", "unlink"))
    charges = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=2**63 - 1),
        default=list,
        max_length=100,
    )
    evidence = serializers.CharField(max_length=300)
    checked = serializers.BooleanField()
    exception = serializers.BooleanField(default=False)

    def validate(self, d):
        ids = d["charges"]
        ensure(
            bool(ids) == (d["action"] == "link") and len(ids) == len(set(ids)),
            "请仅在关联时逐笔选择未重复的应付费用。",
        )
        return d


def fingerprint(req, plan, row):
    return canonical_digest(actor(req), plan.pk, plan.version, plan.digest, row)


def ticket(req, plan, row):
    return signing.dumps([row["draw"], row["slot"], fingerprint(req, plan, row)], salt=SALT)


def restore(req, plan, value):
    try:
        draw, slot, digest = signing.loads(value, salt=SALT, max_age=LIFETIME)
    except (signing.BadSignature, ValueError) as exc:
        raise Conflict("核对凭据已失效，请刷新采购明细。") from exc
    for row in procurement.rows(plan):
        if row["draw"] == draw and row["slot"] == slot and fingerprint(req, plan, row) == digest:
            return row
    raise Conflict("金额、占用或供应商凭据有变化，请重新核对。")


def add_cost(req, job, group, fee):
    form = ChargeSerializer(
        data=dict(
            shipment=job.pk,
            direction="AP",
            item=fee["item"],
            party=group["party"],
            currency=group["currency"],
            amount=fee["buy"],
        ),
        context={"request": req},
    )
    form.is_valid(raise_exception=True)
    c = form.save(workspace=req.workspace, number=next_number(req.workspace, "AP"))
    record_event(req, c, "create", draw=group["draw_number"])
    record_event(req, job, "charge", charge=c.number)
    return c.pk


def unlink(req, draw, row, d):
    if not row["linked"]:
        raise Conflict()
    check = draw.cost_checks.get(workspace=req.workspace, pk=row["linked"], active=True)
    for line in check.lines.select_related("charge").order_by("pk"):
        revise(line, active=False)
        record_event(
            req,
            line.charge,
            "unmatch",
            draw=draw.number,
            revision=check.revision,
            evidence=d["evidence"],
        )
    revise(
        check, active=False, removed_by=req.member, removed_at=timezone.now(), reason=d["evidence"]
    )
    record_event(
        req, draw, "unlink_cost", revision=check.revision, decision=check.pk, evidence=d["evidence"]
    )
    return check


def link(req, draw, row, d):
    if not row["available"]:
        raise Conflict()
    create = d["action"] == "estimate"
    if create:
        ensure(row["allow_estimate"], "请检查已订舱、当前货量和原有应付，暂不能按合同补记预估。")
        if row["other"]:
            ensure(d["exception"], "请核实其他费用没有包含本次采购。")
        chosen = [add_cost(req, draw.shipment, row, fee) for fee in row["lines"]]
    else:
        chosen = d["charges"]
        allowed = {c["id"] for c in row["candidates"]}
        ensure(set(chosen) <= allowed, "请选择本票同供应商及同币种的可用应付。")
        if set(chosen) != set(row["suggested"]) or row["changed"]:
            ensure(d["exception"], "本次关联有差异，请确认已核对货量、服务范围及实际金额。")

    source = (
        Charge.objects.filter(pk__in=chosen, workspace=req.workspace, shipment=draw.shipment)
        .prefetch_related(procurement.bill_lines(req.workspace), "payments")
        .order_by("pk")
    )
    original = [procurement.payable(c) for c in source]
    if len(original) != len(chosen):
        raise Conflict()
    if (
        sum(Decimal(c["amount"]) for c in original) != Decimal(row["expected"])
        and not d["exception"]
    ):
        raise Conflict()
    check = ProcurementCheck.objects.create(
        workspace=req.workspace,
        draw=draw,
        slot=row["slot"],
        revision=len(row["history"]) + 1,
        actor=req.member,
        added=create,
        supplier=row["party"],
        currency=row["currency"],
        evidence=d["evidence"],
        original=original,
        basis={
            k: row[k]
            for k in (
                "expected",
                "lines",
                "changed",
                "suggestion",
                "suggested",
                "candidates",
                "other",
                "version",
                "shipment_version",
            )
        }
        | dict(exception=d["exception"]),
    )
    for c in source:
        ProcurementLine.objects.create(workspace=req.workspace, decision=check, charge=c)
        record_event(
            req,
            c,
            "match_cost",
            draw=draw.number,
            revision=check.revision,
            created=create,
            evidence=d["evidence"],
        )
    record_event(
        req,
        draw,
        "match_cost",
        decision=check.pk,
        supplier=row["party"],
        created=create,
        charges=[c["number"] for c in original],
        evidence=d["evidence"],
    )
    return check


class Procurement(Scoped, APIView):
    write_roles = FINANCE

    @consistent_read
    def get(self, request, pk):
        require(request, COMMERCIAL)
        plan = scoped(request, AllocationPlan, pk)
        may = request.member.role in FINANCE
        return Response(
            dict(
                number=plan.number,
                id=plan.pk,
                currency=plan.currency,
                may=may,
                rows=[
                    dict(row, ticket=ticket(request, plan, row) if may else "")
                    for row in procurement.rows(plan)
                ],
            )
        )

    def post(self, request, pk):
        plan = scoped(request, AllocationPlan, pk)
        form = Decision(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        ensure(request.data.get("checked") is True, "请确认本供应商的采购内容及核对凭据。")
        if d["exception"]:
            ensure(request.data.get("exception") is True, "请逐项复核采购差异。")
        row = restore(request, plan, d["ticket"])
        draw = plan.draws.select_related("shipment").get(
            workspace=request.workspace, pk=row["draw"]
        )
        handler = unlink if d["action"] == "unlink" else link
        check = handler(request, draw, row, d)
        revise(draw)
        return Response(procurement.review(check), status=200 if d["action"] == "unlink" else 201)
