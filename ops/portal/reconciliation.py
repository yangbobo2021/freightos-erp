# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Issue the same redacted period copy in the browser and in the workbook."""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from ..access import FINANCE, Conflict, check_version, positive_id, record_event, require, revise
from ..billing.models import AccountEntry, FundsMovement
from ..billing.period import FIELDS, period_report
from ..billing.statements import workbook
from ..boards.freight import ensure
from ..models import Customer
from ..records import text_input
from ..report_read import consistent_read
from ..sales.presentation import checksum
from . import finance, invoice_data
from .access import ClientEndpoint
from .destinations import label
from .invoice_data import take
from .models import StatementDelivery, StatementReply
from .pages import page, read


def customer(req, st):
    if st.direction != "AR":
        return None
    ws = req.workspace
    company = Customer.objects.filter(
        workspace=ws, name=st.party, active=True, duplicate_of=None
    ).first()
    if not company:
        return None
    # Include contributions to opening balances, even if they have no visible event this period.
    entries = AccountEntry.objects.filter(
        Q(charge__currency=st.currency)
        | Q(
            payment__bank_share__bank_amount__gt=0,
            payment__remittance__currency=st.currency,
            effective_on__gte=st.from_on,
        ),
        workspace=ws,
        charge__party=st.party,
        charge__direction="AR",
        effective_on__lte=st.as_of,
    )
    if entries.exclude(
        Q(charge__shipment__customer=company, charge__shipment__workspace=ws)
        | Q(charge__shipment=None, charge__service_customer=company)
    ).exists():
        return None
    advances = FundsMovement.objects.filter(
        Q(kind="advance", order__direction="AR") | Q(kind="refund", order__direction="AP"),
        workspace=ws,
        order__party=st.party,
        order__currency=st.currency,
        remittance__paid_on__lte=st.as_of,
    )
    if advances.exclude(order__shipment__customer=company, order__shipment__workspace=ws).exists():
        return None
    return company


def current_copy(req, st):
    period = dict(
        from_on=st.from_on, as_of=st.as_of, direction="AR", currency=st.currency, party=st.party
    )
    try:
        saved = period_report(req.workspace, period)
    except ValidationError:
        return None
    if saved != st.payload or saved["digest"] != st.digest:
        return None
    return dict(
        number=st.number,
        office=saved["office"],
        period=saved["period"],
        summary=take(
            saved["summary"],
            "party",
            "currency",
            "items",
            "count",
            "inferred",
            *(k for k in FIELDS if k in saved["summary"]),
        ),
        history=[
            take(
                r,
                "event",
                "day",
                "invoice",
                "job",
                "item",
                "delta",
                *(["cash_delta"] if "cash_delta" in r else []),
                "balance",
                "funds",
                "available",
                "tax",
                "inferred",
            )
            for r in saved["history"]
        ],
        open=[
            take(
                r,
                "invoice",
                "job",
                "item",
                "issued",
                "due",
                "days",
                "amount",
                "paid",
                "balance",
                "inferred",
            )
            for r in saved["open"]
        ],
    )


def messages(d, staff=False):
    result = []
    for x in d.replies.all():
        r = dict(kind=x.kind, at=x.created_at, note=x.note)
        if staff:
            r.update(
                evidence=x.evidence,
                actor=x.actor.user.username if x.actor_id else d.portal.username,
            )
        result.append(r)
    return result


def threads(st):
    return [
        dict(
            id=d.pk,
            version=d.version,
            contact=label(d.portal),
            status=d.status,
            closed=bool(d.hidden_at or d.latest_id),
            messages=messages(d, True),
        )
        for d in st.deliveries.filter(status__in=("issue", "agreed", "answered"))
        .select_related("portal")
        .prefetch_related("replies__actor__user")
        .order_by("-pk")
    ]


def reply(req, d, kind):
    employee = kind == "answered"
    if employee:
        ensure(d.status == "issue", "当前无待回复的对账差异。")
    else:
        ensure(
            d.status in ("pending", "answered") and not d.latest_id, "请核对当前版本及待回复状态。"
        )
    entry = StatementReply.objects.create(
        workspace=req.workspace,
        delivery=d,
        actor=req.member if employee else None,
        kind=kind,
        note=text_input(req, "note", 600, required=kind != "agreed"),
        evidence=text_input(req, "evidence") if employee else "",
    )
    revise(d, status=kind, received_at=d.received_at or timezone.now())
    revise(d.statement)
    record_event(
        req,
        d.statement,
        "statement_" + kind,
        delivery=d.number,
        access=d.portal.number,
        digest=d.digest,
        reply=entry.pk,
        amount=d.original["summary"]["closing"],
    )


def manage(req, st):
    require(req, FINANCE)
    action = req.data.get("action") if req.method == "POST" else None
    if action == "hide":
        finance.hide(req, st)
        return Response(dict(id=st.pk))
    if action == "answer":
        item = get_object_or_404(
            st.deliveries, workspace=req.workspace, pk=positive_id(req.data.get("delivery"))
        )
        if item.version != positive_id(req.data.get("delivery_version")):
            raise Conflict()
        reply(req, item, "answered")
        return Response(dict(id=st.pk))
    company = customer(req, st)
    body = current_copy(req, st) if company else None
    if req.method == "GET":
        return Response(finance.preview(req, st, company if body else None, body))
    ensure(action == "publish" and company, "请核对所有期初、期内往来及预款的客户归属。")
    if not body:
        raise Conflict("本版与当前账目不符，请重新核对并保存。")
    d = finance.create(req, st, company, body, "SD")
    older = StatementDelivery.objects.filter(
        portal=d.portal,
        workspace=req.workspace,
        latest=None,
        statement__from_on=st.from_on,
        statement__as_of=st.as_of,
        statement__party=st.party,
        statement__currency=st.currency,
    ).exclude(pk=d.pk)
    for row in older:
        revise(row, latest=d)
    return Response(dict(id=d.pk, number=d.number))


def active(req):
    return (
        StatementDelivery.objects.filter(
            workspace=req.workspace,
            portal=req.portal,
            hidden_at=None,
            statement__workspace=req.workspace,
            statement__party=req.customer.name,
            statement__direction="AR",
        )
        .select_related("statement")
        .defer("statement__payload")
        .order_by("-statement__as_of", "-pk")
    )


def summary(item):
    doc = finance.original(item)
    return dict(
        id=item.pk,
        version=item.version,
        number=item.statement.number,
        at=item.created_at,
        status=item.status,
        replaced=bool(item.latest_id),
        received=item.received_at,
        digest=item.digest,
        **take(doc["period"], "from_on", "as_of"),
        **take(doc["summary"], "currency", "closing", "available", "overdue", "count"),
    )


def listing(req):
    p = req.query_params
    qs = active(req)
    if term := read(p, "q"):
        qs = qs.filter(statement__number__icontains=term)
    if code := read(p, "currency"):
        qs = qs.filter(statement__currency=code.upper())
    if p.get("date"):
        day = s.DateField().run_validation(p["date"])
        qs = qs.filter(statement__from_on__lte=day, statement__as_of__gte=day)
    groups = dict(
        pending=Q(status__in=("pending", "answered"), latest=None),
        issue=Q(status="issue"),
        agreed=Q(status="agreed"),
        old=Q(latest__isnull=False),
    )
    return page(p, qs, summary, groups)


def related(req, item):
    charge_ids = {x["charge"] for x in item.statement.payload["open"]}
    if not charge_ids:
        return {}
    return dict(
        invoice_data.rows(req)
        .filter(
            bill__currency=item.statement.currency,
            bill__lines__reserved=True,
            bill__lines__charge__in=charge_ids,
        )
        .values_list("bill__reference", "id")
        .distinct()
    )


class Statements(ClientEndpoint):
    scopes = ("billing",)

    @consistent_read
    def get(self, request, pk=None, sheet=False):
        if pk is None:
            return Response(listing(request))
        item = get_object_or_404(active(request), pk=positive_id(pk))
        doc = finance.original(item)
        if sheet:
            return workbook(request, doc, doc["number"], public=True)
        return Response(
            dict(**summary(item), report=doc, messages=messages(item), links=related(request, item))
        )

    def post(self, request, pk=None, sheet=False):
        ensure(pk and not sheet, "请指定对账单。")
        d = get_object_or_404(active(request), pk=positive_id(pk))
        check_version(request, d)
        if request.data.get("digest") != d.digest or checksum(d.original) != d.digest:
            raise Conflict()
        kind = s.ChoiceField(choices=("issue", "agreed")).run_validation(request.data.get("action"))
        reply(request, d, kind)
        return Response(dict(id=d.pk))
