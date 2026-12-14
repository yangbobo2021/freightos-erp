# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A payment notice is customer evidence. Only a finance decision can touch the ledger."""

import json
from decimal import Decimal
from io import BytesIO

from django.db.models import Prefetch, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from ..access import Conflict, check_version, next_number, positive_id, record_event, revise
from ..billing.identity import identity
from ..boards.freight import ensure
from ..files import limited, read_file
from ..money import formatted, require_amount
from ..records import text_input
from ..report_read import consistent_read
from . import invoice_data
from .access import ClientEndpoint
from .models import AdviceBill, ReceiptAdvice
from .pages import page, read
from .submissions import checked


class Item(s.Serializer):
    delivery = s.IntegerField(min_value=1, max_value=2**63 - 1)
    token = s.CharField(max_length=64)
    amount = s.DecimalField(19, 3, min_value=Decimal("0.001"))


class Transfer(s.Serializer):
    reference = s.CharField(max_length=100)
    sender = s.CharField(max_length=160)
    paid_on = s.DateField()
    currency = s.CharField(max_length=3)
    amount = s.DecimalField(19, 3, min_value=Decimal("0.001"))
    note = s.CharField(max_length=600, allow_blank=True, required=False, default="")


def active_for(ws, customer):
    return ReceiptAdvice.objects.filter(
        Q(portal__customer=customer) | Q(captured_for=customer),
        workspace=ws,
        state__in=("pending", "posted", "linked"),
    )


def accept(req):
    details = Transfer(data=req.data)
    details.is_valid(raise_exception=True)
    d = details.validated_data
    ensure(d["paid_on"] <= timezone.localdate(), "付款日不能晚于今天。")
    raw = req.data.get("items")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError) as error:
            raise s.ValidationError("请核对选中账单。") from error
    form = Item(data=raw, many=True, allow_empty=False, max_length=100)
    form.is_valid(raise_exception=True)
    selection = form.validated_data
    keys = {x["delivery"] for x in selection}
    deliveries = invoice_data.rows(req).in_bulk(keys)
    ensure(len(selection) == len(keys) == len(deliveries), "仅可选择不同的本人可见账单。")
    code = d["currency"]
    require_amount(d["amount"], code)
    ensure(sum(x["amount"] for x in selection) == d["amount"], "分配合计应等于付款金额。")
    items = []
    for entry in selection:
        release = deliveries[entry["delivery"]]
        actual = invoice_data.summary(release, req.customer)
        if actual["token"] != entry["token"]:
            raise Conflict("账单已更新，请重选。")
        ensure(
            actual["currency"] == code and actual["state"] == "issued",
            "请选择同币种、无异议且有效的账单。",
        )
        ensure(release.bill.issue_on <= d["paid_on"], "付款早于开立日，请联系货代核对预款。")
        amt = require_amount(entry["amount"], code)
        ensure(amt <= Decimal(actual["current"]), "指定金额超过账单更正后金额。")
        items.append(
            AdviceBill(
                workspace=req.workspace, delivery=release, amount=amt, observed=actual["balance"]
            )
        )
    key = identity("AR/" + str(req.customer.pk) + "/" + code, req.customer.name, d["reference"])
    active = active_for(req.workspace, req.customer)
    ensure(not active.filter(identity=key).exists(), "该付款参考已经提交，请联系财务核对。")
    if req.FILES:
        ensure(len(req.FILES) == 1 and len(req.FILES.getlist("file")) == 1, "每次可附一份凭据。")
        upload = req.FILES["file"]
        ensure(len(upload.name) <= 200, "文件名不能超过 200 个字符。")
        content = limited(upload)
        file = read_file(upload.name, content)
        ensure(
            not active.filter(checksum=file["checksum"]).exists(),
            "该凭据已经提交，请联系财务核对。",
        )
        d.update(file, size=len(content))
    a = ReceiptAdvice.objects.create(
        workspace=req.workspace,
        number=next_number(req.workspace, "RN"),
        portal=req.portal,
        identity=key,
        **d,
    )
    for x in items:
        x.advice = a
    AdviceBill.objects.bulk_create(items)
    record_event(
        req,
        a,
        "submit_advice",
        access=req.portal.number,
        amount=a.amount,
        currency=a.currency,
        checksum=a.checksum,
        items=len(items),
    )
    return a


def rows(ws):
    return (
        ReceiptAdvice.objects.filter(workspace=ws)
        .select_related(
            "portal__customer", "captured_for", "entered_by__user", "remittance", "reviewer__user"
        )
        .defer("text", "data", "capture")
        .prefetch_related(
            "remittance__allocations",
            Prefetch(
                "items",
                queryset=AdviceBill.objects.select_related("delivery__bill", "captured_bill").defer(
                    "delivery__original"
                ),
            ),
        )
        .order_by("-created_at", "-pk")
    )


def as_seen(a, detail=False, staff=False):
    code = a.currency

    def money(x):
        return formatted(x, code)

    applied = (
        sum((x.amount for x in a.remittance.allocations.all() if not x.reversed_reason), Decimal(0))
        if a.remittance_id
        else Decimal(0)
    )
    state = a.state
    if a.remittance_id:
        state = "confirmed" if applied == a.amount else "partial" if applied else "reversed"
    data = dict(
        id=a.pk,
        version=a.version,
        number=a.number,
        state=state,
        currency=code,
        amount=money(a.amount),
        effective=money(applied),
        reference=a.reference,
        paid_on=str(a.paid_on),
        at=a.created_at,
        decision=a.decision,
        count=len(a.items.all()),
        booked_on=str(a.remittance.paid_on) if a.remittance_id else None,
    )
    if staff:
        data.update(
            company=a.customer.name,
            contact=a.portal.contact if a.portal_id else a.entered_by.user.username,
            channel="portal" if a.portal_id else "inbox",
            reviewer=a.reviewer.user.username if a.reviewer_id else "",
            receipt=a.remittance_id,
            receipt_number=a.remittance.number if a.remittance_id else "",
            action=a.state,
        )
    if not detail:
        return data
    data.update(
        sender=a.sender,
        note=a.note,
        filename=a.filename,
        checksum=a.checksum,
        size=a.size,
        reply=a.reply,
        items=[],
    )
    for line in a.items.all():
        r = line.delivery
        obj = dict(
            delivery=r.pk if r and not r.hidden_at else None,
            amount=money(line.amount),
            reference=line.bill.reference if staff or (r and not r.hidden_at) else "",
        )
        if staff:
            obj.update(
                bill=line.bill.pk,
                observed=money(line.observed),
                version=line.bill.version,
                delivery_number=r.number if r else "",
            )
        data["items"].append(obj)
    return data


def download(a):
    ensure(a.size, "此通知没有附件。")
    return FileResponse(
        BytesIO(checked(a)),
        filename=a.filename,
        as_attachment=True,
        content_type="application/octet-stream",
    )


class Notices(ClientEndpoint):
    scopes = ("billing", "remit")
    throttle_classes = [ScopedRateThrottle]

    def get_throttles(self):
        self.throttle_scope = "intake" if self.request.method == "POST" else None
        return super().get_throttles()

    def qs(self, req):
        return rows(req.workspace).filter(portal=req.portal, portal__customer=req.customer)

    @consistent_read
    def get(self, request, pk=None, file=False):
        qs = self.qs(request)
        if pk:
            a = get_object_or_404(qs, pk=positive_id(pk))
            if file:
                return download(a)
            return Response(as_seen(a, True))
        p = request.query_params
        if term := read(p, "q"):
            qs = qs.filter(Q(reference__icontains=term) | Q(number__icontains=term))
        if code := read(p, "currency"):
            qs = qs.filter(currency=code.upper())
        return Response(
            page(
                p,
                qs,
                as_seen,
                dict(
                    pending=Q(state="pending"),
                    done=Q(remittance__isnull=False),
                    closed=Q(state__in=("returned", "withdrawn")),
                ),
            )
        )

    def post(self, request, pk=None, file=False):
        ensure(not file, "请核对提交地址。")
        if pk is None:
            a = accept(request)
            return Response(dict(id=a.pk), status=201)
        a = get_object_or_404(self.qs(request), pk=positive_id(pk))
        check_version(request, a)
        ensure(
            a.state == "pending" and request.data.get("action") == "withdraw",
            "仅待核实通知可以撤回。",
        )
        revise(a, state="withdrawn", decision=timezone.now(), reply=text_input(request, "note"))
        record_event(request, a, "withdraw_advice", reason=a.reply, access=request.portal.number)
        return Response(dict(id=a.pk))
