# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shipping instructions are proposals. Only a staff disposition can create a shipment."""

import unicodedata
from decimal import Decimal

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from ..access import (
    DESK,
    SALES,
    Conflict,
    check_version,
    next_number,
    positive_id,
    record_event,
    revise,
)
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..extraction import MAIL_KEYS, extract
from ..models import Shipment
from ..movement import LANE_FIELDS, REVIEWED
from ..records import RecordSerializer, text_input
from ..sales.presentation import checksum
from . import quotes
from .access import ClientEndpoint, permitted, require
from .models import FreightRequest
from .pages import page, read
from .tracking import published

OPEN = ("submitted", "change")
LIVE = (*OPEN, "opened")
SLUG = "client-bookings"
STATUS = {
    "submitted": "待受理|Submitted",
    "change": "待补正|Correction requested",
    "opened": "已受理|Opened",
    "declined": "未受理|Declined",
    "withdrawn": "已撤回|Withdrawn",
}
LANE = (*LANE_FIELDS, "category", "equipment", "quantity", "goods")
FIELDS = (
    *LANE,
    "reference",
    "packages",
    "weight",
    "volume",
    "ready_on",
    "incoterm",
    "shipper",
    "consignee",
)


class Details(RecordSerializer):
    deliver_by = s.DateField(allow_null=True, required=False)

    class Meta:
        model = Shipment
        fields = (*FIELDS, "deliver_by")
        extra_kwargs = {k: dict(required=True) for k in LANE}

    def validate(self, attrs):
        super().validate(attrs)
        for key in ("reference", "goods", "ready_on", "packages", "weight"):
            ensure(
                attrs.get(key),
                {
                    "reference": "请填写客户参考号。",
                    "goods": "请填写品名。",
                    "ready_on": "请填写货好日。",
                    "packages": "请填写件数。",
                    "weight": "请填写正数毛重。",
                }[key],
            )
        if attrs.get("volume") is not None:
            ensure(attrs["volume"] > 0, "体积请输入正数。")
        if end := attrs.get("deliver_by"):
            ensure(
                end >= max(timezone.localdate(), attrs["ready_on"]),
                "到达要求不能早于今天或货好日。",
            )
        return attrs


def extracted(instructions):
    return {
        k: v for k, v in extract(instructions, MAIL_KEYS).items() if k in (*FIELDS, "deliver_by")
    }


def assert_match(item, cargo):
    terms = quotes.original(item)
    q = item.quote
    if item.hidden_at or item.status != "accepted" or not quotes.current(q):
        raise Conflict("报价已变更，请核对委托条件并联系货代。")
    for key in LANE:
        if terms[key] not in (None, "") and terms[key] != cargo[key]:
            raise Conflict("报价与当前运输要求不一致，请重新核价。")
    for key in ("weight", "volume"):
        if terms[key] and (not cargo.get(key) or Decimal(terms[key]) != Decimal(cargo[key])):
            raise Conflict("件重体积与报价不一致，请重新核价。")
    for key, term in (("ready_on", "ready"), ("deliver_by", "requested")):
        if terms[term] and cargo.get(key) != terms[term]:
            raise Conflict("报价中的日期与此委托不一致，请重新核实。")
    end = terms["expected"]
    if end and (end < cargo["ready_on"] or cargo.get("deliver_by") and cargo["deliver_by"] < end):
        raise Conflict("委托日期与报价时效不符，请重新核价。")
    if (
        not terms["ready"]
        and q.timing.get("start")
        and cargo["ready_on"] > q.timing["start"]
        and end
    ):
        raise Conflict("货好日晚于报价起运日，请重新核实到达时间。")


def contact_offer(req, cargo, previous):
    raw = req.data.get("release")
    if previous and bool(raw) != bool(previous.release_id):
        raise Conflict("更正时请沿用原报价关联。")
    if not raw:
        return None
    require(req, "quotes")
    item = quotes.visible(req, raw)
    if previous and previous.release_id != item.pk:
        raise Conflict("更正时请沿用原报价关联。")
    if req.data.get("offer_digest") != item.digest:
        raise Conflict("请重新核对报价原件。")
    assert_match(item, cargo)
    return item


def digest(ref, instructions, cargo, item):
    return checksum(
        dict(
            reference=ref,
            instructions=instructions,
            cargo=cargo,
            offer=item.digest if item else None,
        )
    )


def checked(order):
    v = order.editions.get(revision=order.revision)
    if v.checksum != digest(order.reference, v.instructions, v.cargo, order.release):
        raise Conflict("委托资料校验失败，请联系货代。")
    return v


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def prepare(req, previous=None):
    if previous:
        ensure(previous.state == "change", "只有待补正的委托可以修改。")
    details = Details(data=req.data.get("cargo"))
    details.is_valid(raise_exception=True)
    cargo = dict(details.data)
    ref = cargo["reference"]
    identity = normalized(ref)
    ensure(0 < len(identity) <= 360, "请核对客户参考号。")
    if previous:
        ensure(previous.reference == ref, "更正时请沿用原参考号。")
    instructions = text_input(req, "instructions", 4000, False)
    item = contact_offer(req, cargo, previous)
    active = FreightRequest.objects.filter(customer=req.customer, state__in=LIVE)
    if previous:
        active = active.exclude(pk=previous.pk)
    if active.filter(normalized=identity).exists() or item and active.filter(release=item).exists():
        raise Conflict("参考号或报价已用于委托，请联系货代核对。")
    data = dict(
        cargo=cargo,
        extracted=extracted(instructions),
        instructions=instructions,
        checksum=digest(ref, instructions, cargo, item),
    )
    return item, data


def action(req, r):
    path = route(SLUG, r.pk)
    resolve_action(req, path, SLUG, r.number + " · " + STATUS[r.state].split("|")[0])
    if r.state in OPEN:
        title = (
            "跟进订舱补正"
            if r.state == "change"
            else ("核实报价并受理订舱" if r.release_id else "核实客户订舱委托")
        )
        eligible = SALES if r.release_id and r.state == "submitted" else DESK
        request_action(
            req,
            path,
            SLUG,
            title + " · " + r.number,
            r.origin + " → " + r.destination + " · " + r.reference,
            owner=r.owner if r.owner_id and r.owner.role in eligible else None,
            due=min(timezone.localdate(), r.ready_on) if r.state == "submitted" else r.ready_on,
        )


def submit(req, r=None):
    item, data = prepare(req, r)
    if data["checksum"] != req.data.get("checksum"):
        raise Conflict("委托已改变，请重新核对后提交。")
    values = data["cargo"]
    ref = values["reference"]
    fields = {k: values[k] for k in ("mode", "origin", "destination")}
    fields["ready_on"] = s.DateField().run_validation(values["ready_on"])
    fields["deliver_by"] = s.DateField(allow_null=True).run_validation(values.get("deliver_by"))
    if r:
        ensure(checked(r).checksum != data["checksum"], "请按补正意见更新后再提交。")
        revise(r, revision=r.revision + 1, state="submitted", **fields)
    else:
        r = FreightRequest.objects.create(
            workspace=req.workspace,
            number=next_number(req.workspace, "CB"),
            access=req.portal,
            customer=req.customer,
            reference=ref,
            normalized=normalized(ref),
            release=item,
            **fields,
        )
    r.editions.create(workspace=req.workspace, revision=r.revision, **data)
    record_event(
        req, r, "client_submit", access=req.portal.pk, revision=r.revision, digest=data["checksum"]
    )
    action(req, r)
    return r


def withdraw(req, r):
    ensure(r.state in OPEN, "该委托已办理。如需变更，请联系货代。")
    revise(r, state="withdrawn", withdrawal=text_input(req, "note"))
    record_event(
        req, r, "client_withdraw", access=req.portal.pk, revision=r.revision, reason=r.withdrawal
    )
    action(req, r)


def rows(req):
    return FreightRequest.objects.filter(
        workspace=req.workspace, customer=req.customer, access=req.portal
    )


def get(req, pk):
    return get_object_or_404(rows(req).select_related("release", "shipment"), pk=positive_id(pk))


def summary(r):
    return dict(
        id=r.pk,
        version=r.version,
        reference=r.reference,
        revision=r.revision,
        state=r.state,
        number=r.number,
        mode=r.mode,
        origin=r.origin,
        destination=r.destination,
        ready_on=r.ready_on,
        deliver_by=r.deliver_by,
        updated=r.updated_at,
    )


def detail(req, r):
    v = checked(r)
    item = None
    if r.release_id and permitted(req, "quotes"):
        if offer := quotes.rows(req).filter(pk=r.release_id).first():
            item = dict(id=offer.pk, digest=offer.digest, number=quotes.original(offer)["number"])
    job = None
    if r.shipment_id and permitted(req, "track"):
        job = published(req).filter(pk=r.shipment_id).values("id", "number", "stage").first()
    history = list(
        r.editions.values(
            "revision",
            "created_at",
            "instructions",
            "cargo",
            "checksum",
            "answer",
            "result",
            "answered_at",
        )
    )
    return dict(
        **summary(r),
        editions=history,
        shipment=job,
        release=item,
        quoted=bool(r.release_id),
        withdrawal=r.withdrawal,
        special=v.cargo["category"] in REVIEWED,
        cancelled=bool(r.shipment_id and r.shipment.stage == "cancelled"),
    )


class Preview(ClientEndpoint):
    scopes = ("booking",)
    readonly_post = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "intake"

    def post(self, request):
        if request.data.get("action") == "extract":
            return Response(dict(fields=extracted(text_input(request, "instructions", 4000))))
        ident = request.data.get("request")
        existing = get(request, ident) if ident else None
        if existing:
            check_version(request, existing)
        item, data = prepare(request, existing)
        return Response(
            dict(
                **data,
                special=data["cargo"]["category"] in REVIEWED,
                offer=item.presentation["number"] if item else "",
            )
        )


class Bookings(ClientEndpoint):
    scopes = ("booking",)

    def get(self, request, pk=None):
        if pk is not None:
            return Response(detail(request, get(request, pk)))
        q = rows(request)
        if term := read(request.query_params, "q"):
            q = q.filter(
                Q(reference__icontains=term)
                | Q(number__icontains=term)
                | Q(origin__icontains=term)
                | Q(destination__icontains=term)
            )
        return Response(
            page(
                request.query_params,
                q.order_by("-updated_at", "-pk"),
                summary,
                dict(
                    action=Q(state="change"),
                    submitted=Q(state="submitted"),
                    opened=Q(state="opened"),
                    closed=Q(state__in=("declined", "withdrawn")),
                ),
            )
        )

    def post(self, request, pk=None):
        if pk is None:
            r = submit(request)
        else:
            r = get(request, pk)
            check_version(request, r)
            if request.data.get("action") == "withdraw":
                withdraw(request, r)
            else:
                ensure(request.data.get("action") == "amend", "请选择补正或撤回。")
                submit(request, r)
        return Response(
            dict(id=r.pk, version=r.version, number=r.number), status=200 if pk else 201
        )
