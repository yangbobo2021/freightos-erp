# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Customer-specific sell tariffs. Estimates are read-only and never consume capacity."""

from decimal import Decimal

from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from ..access import positive_id, revise
from ..boards.base import stamp, table
from ..boards.forms import Lookup, area, day, proof, ref
from ..boards.freight import ensure
from ..contracts import space
from ..models import Quote
from ..movement import Category, Direction, Mode
from ..sales import presentation
from .access import ClientEndpoint
from .destinations import label, named
from .models import ClientAccess, ClientRate
from .pages import page, read

FIELDS = (
    "mode",
    "direction",
    "category",
    "origin",
    "destination",
    "equipment",
    "currency",
    "carrier",
    "basis",
    "divisor",
)
CONTACTS = Lookup(
    ClientAccess,
    ("contact", "username", "number"),
    label,
    lambda q, req, quota: (
        named(q, req, quota.customer, rights=("quotes",))
        if quota and quota.customer_id
        else q.none()
    ),
)


def current(v, terms):
    r = v.rate
    return {
        **{k: getattr(r, k) for k in FIELDS},
        "rate": r.number,
        "seq": v.seq,
        "start": str(max(r.valid_from, v.quota.pool.start)),
        "end": str(min(r.valid_until, v.quota.pool.end)),
        "terms": terms,
        "price": str(r.sell),
        "minimum": str(r.minimum_sell),
        "step": str(r.increment),
        "breaks": [
            dict(threshold=x["threshold"], price=x["sell"], higher=x["higher"]) for x in r.breaks
        ],
        "extras": [
            dict(item=x["item"], basis=x["basis"], price=x["sell"], currency=x["currency"])
            for x in v.extras
            if Decimal(x["sell"]) > 0
        ],
    }


def active(q):
    now = timezone.localdate()
    return bool(
        q.customer_id
        and q.customer.active
        and q.state == "active"
        and q.pool.state == "active"
        and q.pool.end >= now
        and q.tariffs.filter(
            state="active",
            reviewed_by__isnull=False,
            rate__active=True,
            rate__valid_from__lte=now,
            rate__valid_until__gte=now,
        ).exists()
    )


def share_fields(q):
    return [
        ref("contact", "指定报价联系人|Price recipient", CONTACTS),
        day(
            "until",
            "可查阅至|Access until",
            default=str(q.tariffs.get(state="active").rate.valid_until),
        ),
        area("terms", "对客适用范围和除外项目|Public scope and exclusions", 600, True),
        proof("公开依据（内部）|Authority (internal)"),
    ]


def share(board, q, d):
    v = q.tariffs.select_related("rate").get(state="active")
    ensure(
        v.reviewed_by_id and v.reviewed_by_id != v.proposed_by_id and v.reviewed_at,
        "请先独立复核协议价。",
    )
    until = d["until"]
    ensure(timezone.localdate() <= until <= v.rate.valid_until, "请在价表有效期内设置查阅期限。")
    ensure(
        not v.shares.filter(access=d["contact"], hidden_at=None).exists(),
        "此版本已向该联系人开放。请先收回原授权。",
    )
    board.add(
        ClientRate,
        access=d["contact"],
        shared_by=board.req.member,
        tariff=v,
        until=until,
        evidence=d["evidence"],
        presentation=current(v, d["terms"]),
    )


def history(q):
    return (
        ClientRate.objects.filter(tariff__quota=q, workspace_id=q.workspace_id)
        .select_related("access", "tariff", "shared_by__user", "hidden_by__user")
        .order_by("-pk")
    )


def shared(q):
    return table(
        "客户查阅授权|Portal access",
        [
            "版本|Revision",
            "收件人|Recipient",
            "查阅至|Through",
            "对客条款|Public terms",
            "发布人|Shared by",
            "依据|Authority",
            "收回人|Revoked by",
            "收回时间|When",
            "原因|Reason",
        ],
        [
            [
                a.tariff.seq,
                label(a.access),
                a.until,
                a.presentation["terms"],
                a.shared_by.user.username,
                a.evidence,
                a.hidden_by.user.username if a.hidden_by_id else "",
                stamp(a.hidden_at),
                a.reason,
            ]
            for a in history(q)
        ],
    )


def withdraw(board, q, d):
    grant = d["grant"]
    ensure(grant.tariff.quota_id == q.pk and not grant.hidden_at, "请核实查阅授权。")
    revise(grant, hidden_at=timezone.now(), hidden_by=board.req.member, reason=d["evidence"])


REVOKE = Lookup(
    ClientRate,
    ("access__contact", "access__username", "tariff__rate__number"),
    lambda a: label(a.access) + " · V" + str(a.tariff.seq),
    lambda rows, req, q: rows.filter(tariff__quota=q, hidden_at=None).select_related(
        "tariff", "access"
    ),
)


def rows(req):
    now = timezone.localdate()
    return (
        ClientRate.objects.filter(
            workspace=req.workspace,
            access=req.portal,
            hidden_at=None,
            until__gte=now,
            tariff__workspace=req.workspace,
            tariff__state="active",
            tariff__reviewed_by__isnull=False,
            tariff__quota__state="active",
            tariff__quota__customer=req.customer,
            tariff__quota__pool__state="active",
            tariff__quota__pool__end__gte=now,
            tariff__rate__active=True,
            tariff__rate__valid_until__gte=now,
            tariff__rate__valid_from__lte=now,
        )
        .exclude(tariff__reviewed_by=F("tariff__proposed_by"))
        .select_related("tariff__quota__pool", "tariff__quota__customer", "tariff__rate")
        .order_by("-pk")
    )


def item(a):
    public = current(a.tariff, a.presentation["terms"])
    if a.presentation != public:
        raise NotFound("专属价已更新，请核对。")
    return dict(id=a.pk, until=a.until, **public)


class Request(s.Serializer):
    ready = s.DateField()
    deadline = s.DateField(required=False, allow_null=True)
    quantity = s.IntegerField(min_value=1, max_value=999)
    weight = s.DecimalField(
        max_digits=13, decimal_places=3, min_value=Decimal("0.001"), allow_null=True, required=False
    )
    volume = s.DecimalField(
        max_digits=11, decimal_places=3, min_value=Decimal("0.001"), allow_null=True, required=False
    )

    def validate(self, d):
        ensure(d["ready"] >= timezone.localdate(), "请从今天开始选择备货日。")
        ensure(not d.get("deadline") or d["deadline"] >= d["ready"], "到达要求早于备货日。")
        return d


def estimate(a, data):
    form = Request(data=data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    v = a.tariff
    r = v.rate
    allowed = tuple(FIELDS) + (
        "increment",
        "sell",
        "buy",
        "minimum_sell",
        "minimum_buy",
        "breaks",
        "valid_until",
    )
    hypothetical = Quote(
        **{k: getattr(r, k) for k in allowed},
        customer=a.access.customer,
        customer_snapshot={"name": a.access.customer.name},
        surcharges=v.extras,
        quantity=d["quantity"],
        weight=d.get("weight"),
        volume=d.get("volume"),
        ready_on=d["ready"],
    )
    plan = space.commercial(r, hypothetical, check=False, deadline=d.get("deadline"))
    info = presentation.projection(hypothetical)
    return {
        **{k: info[k] for k in ("lines", "totals", "quantity", "weight", "volume")},
        **{
            k: plan[k]
            for k in ("ready", "departure", "arrival", "within", "on_time", "deadline", "latest")
        },
        "possible": plan["within"] and plan["capacity_ok"] and plan["on_time"],
    }


class Prices(ClientEndpoint):
    scopes = ("quotes",)

    def get(self, request, pk=None):
        q = rows(request)
        params = request.query_params
        if pk is not None:
            a = get_object_or_404(q, pk=positive_id(pk))
            return Response(item(a))
        if term := read(params, "q"):
            q = q.filter(
                Q(tariff__rate__origin__icontains=term)
                | Q(tariff__rate__destination__icontains=term)
                | Q(tariff__rate__carrier__icontains=term)
                | Q(tariff__rate__number__icontains=term)
            )
        for key, options in (
            ("mode", Mode.values),
            ("direction", Direction.values),
            ("category", Category.values),
        ):
            if choice := read(params, key, options):
                q = q.filter(**{"tariff__rate__" + key: choice})
        return Response(page(params, q, item))


class Estimate(ClientEndpoint):
    scopes = ("quotes",)
    readonly_post = True

    def post(self, request, pk):
        a = get_object_or_404(rows(request), pk=positive_id(pk))
        item(a)
        return Response(estimate(a, request.data))
