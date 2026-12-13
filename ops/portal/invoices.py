# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Admit a customer response into the very same bill hold as a staff dispute."""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.response import Response

from ..access import FINANCE, Conflict, check_version, positive_id, record_event, require, revise
from ..billing.models import BillContact, BillLine
from ..boards.freight import ensure
from ..models import Membership
from ..records import text_input
from ..report_read import consistent_read
from . import finance
from . import invoice_data as data
from .access import ClientEndpoint
from .pages import page, read


@consistent_read
def manage(req, b):
    require(req, FINANCE)
    if req.method == "POST" and req.data.get("action") == "hide":
        finance.hide(req, b)
        return Response(dict(id=b.pk))
    company = data.customer(b) if b.state in ("issued", "held") else None
    body = data.copy(b) if company else None
    if req.method == "GET":
        return Response(finance.preview(req, b, company, body))
    ensure(
        req.data.get("action") == "publish" and company,
        "仅可发布同一签约客户名下已开立的应收账单。",
    )
    days = s.IntegerField(min_value=1, max_value=365).run_validation(req.data.get("response_days"))
    d = finance.create(req, b, company, body, "BD", response_days=days)
    return Response(dict(id=d.pk, number=d.number))


def listing(req):
    p = req.query_params
    qs = data.rows(req)
    if term := read(p, "q"):
        qs = qs.filter(Q(bill__reference__icontains=term) | Q(bill__number__icontains=term))
    if code := read(p, "currency"):
        qs = qs.filter(bill__currency=code.upper())
    ongoing = BillLine.objects.filter(
        bill_id=OuterRef("bill_id"),
        edition=OuterRef("bill__edition"),
        charge__state="invoiced",
        reserved=True,
    )
    qs = qs.annotate(outstanding=Exists(ongoing))
    groups = dict(
        unread=Q(received_at=None),
        open=Q(outstanding=True),
        overdue=Q(outstanding=True, bill__due_on__lt=timezone.localdate()),
        held=Q(bill__state__in=("held", "adjusting")),
        paid=Q(outstanding=False, bill__state="issued"),
        void=Q(bill__state="void"),
    )
    return page(p, qs, lambda x: data.summary(x, req.customer), groups)


def respond(req, item):
    b = item.bill
    check_version(req, b)
    before = data.summary(item, req.customer)
    if before["token"] != req.data.get("token"):
        raise Conflict("余额或签收记录已更新，请重新核对。")
    event = s.ChoiceField(choices=("delivered", "disputed")).run_validation(req.data.get("action"))
    issue = event == "disputed"
    note = text_input(req, "note", required=issue)
    today = timezone.localdate()
    follow = {}
    if issue:
        ensure(
            b.state == "issued" and Decimal(before["balance"]) > 0,
            "仅可对未暂停且有未结款的账单提出异议。",
        )
        members = Membership.objects.filter(
            workspace=req.workspace, active=True, role__in=FINANCE, user__is_active=True
        )
        owner = (
            members.filter(pk=item.actor_id).first()
            or members.filter(pk=b.reviewer_id).first()
            or members.order_by("pk").first()
        )
        ensure(owner, "暂无财务负责人，请联系货代。")
        follow = dict(owner=owner, due_on=today + timedelta(days=item.response_days))
    else:
        ensure(not item.received_at, "本版已签收。")
        revise(item, received_at=timezone.now())
    log = BillContact.objects.create(
        workspace=req.workspace,
        bill=b,
        delivery=item,
        event=event,
        occurred_on=today,
        channel="portal",
        party=req.portal.contact,
        reason=note,
        public_note=note,
        evidence=item.number + " · " + item.digest,
        **follow,
    )
    revise(b, state="held" if issue else b.state)
    record_event(
        req,
        b,
        event,
        delivery=item.number,
        digest=item.digest,
        access=req.portal.number,
        contact=log.pk,
        reason=note,
        owner=log.owner_id,
        due=log.due_on,
        balance=before["balance"],
    )


class Invoices(ClientEndpoint):
    scopes = ("billing",)

    @consistent_read
    def get(self, request, pk=None):
        if pk is None:
            return Response(listing(request))
        item = get_object_or_404(data.rows(request), pk=positive_id(pk))
        return Response(data.details(item, request.customer))

    def post(self, request, pk=None):
        item = get_object_or_404(data.rows(request), pk=positive_id(pk))
        respond(request, item)
        return Response(dict(id=item.pk))
