# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Named, revocable delivery and explicit customer decisions on frozen commercial terms."""

from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from ..access import SALES, Conflict, check_version, positive_id, record_event, require, revise
from ..boards.freight import ensure
from ..contracts import space
from ..records import text_input
from ..sales import offers, presentation
from ..sales.models import QuoteRelease
from .access import ClientEndpoint, permitted
from .destinations import label, named
from .models import ClientAccess
from .pages import page, read
from .tracking import published


def choices(req, q):
    require(req, SALES)
    qs = named(
        ClientAccess.objects.filter(workspace=req.workspace), req, q.customer, rights=("quotes",)
    )
    if q.enquiry_id and q.enquiry.portal_id:
        qs = qs.filter(pk=q.enquiry.portal_id)
    return qs.order_by("contact", "pk")


def recipients(req, q):
    return [dict(id=a.pk, version=a.version, label=label(a)) for a in choices(req, q)]


def publish(req, q):
    recipient = get_object_or_404(choices(req, q), pk=positive_id(req.data.get("contact")))
    if recipient.version != positive_id(req.data.get("contact_version")):
        raise Conflict("授权已更新，请重新确认接收人。")
    offers.issue(req, q, portal=recipient)
    record_event(
        req,
        q,
        "portal_publish",
        access=recipient.pk,
        recipient=label(recipient),
        digest=q.publication.digest,
    )


def hide(req, q):
    require(req, SALES)
    r = getattr(q, "publication", None)
    ensure(r and r.portal_id and not r.hidden_at, "没有对门户开放的报价。")
    revise(r, hidden_at=timezone.now(), hidden_by=req.member, reason=text_input(req, "reason"))
    revise(q)
    record_event(req, q, "portal_hide", access=r.portal_id, digest=r.digest, reason=r.reason)


def rows(req):
    return QuoteRelease.objects.filter(
        workspace=req.workspace,
        portal=req.portal,
        quote__workspace=req.workspace,
        quote__customer=req.customer,
        channel="portal",
        hidden_at=None,
    ).select_related("quote")


def original(item):
    if presentation.checksum(item.presentation) != item.digest:
        raise Conflict("报价原件校验失败，请联系货代。")
    return item.presentation


def summary(item):
    q = item.quote
    data = original(item)
    return dict(
        id=item.pk,
        version=q.version,
        issued=item.issued_on,
        decision=item.replied_on,
        status=item.status,
        converted=q.state == "won",
        withdrawn=q.state == "void" and item.status not in ("change", "declined"),
        expired=q.valid_until < timezone.localdate(),
        **{
            k: data[k]
            for k in (
                "number",
                "valid_until",
                "origin",
                "destination",
                "direction",
                "mode",
                "goods",
                "totals",
            )
        },
    )


def from_inquiry(req, mail):
    return [summary(r) for r in rows(req).filter(quote__enquiry=mail).order_by("-pk")]


def current(q):
    if q.state != "approved" or q.valid_until < timezone.localdate():
        return False
    if q.enquiry_id and q.enquiry.state in ("archived", "won"):
        return False
    try:
        presentation.current(q)
        space.confirm(q)
    except APIException:
        return False
    return True


def detail(req, item):
    q = item.quote
    respond = q.state == "approved" and item.status in offers.OPEN
    shipment = None
    if q.state == "won" and permitted(req, "track"):
        shipment = published(req).filter(quote=q).values("id", "number").first()
    booking = None
    eligible = permitted(req, "booking") and item.status == "accepted"
    if eligible:
        booking = (
            item.orders.filter(access=req.portal, state__in=("submitted", "change", "opened"))
            .values("id", "number")
            .first()
        )
    return dict(
        **summary(item),
        booking=booking,
        can_book=bool(eligible and not booking and current(q)),
        digest=item.digest,
        copy=item.presentation,
        revision=item.version_sent,
        inquiry=q.enquiry_id if q.enquiry_id and q.enquiry.portal_id == req.portal.pk else None,
        shipment=shipment,
        respond=respond,
        valid=respond and current(q),
        replies=list(
            item.timeline.filter(portal=req.portal).values("kind", "event_on", "evidence")
        ),
    )


def respond(req, item):
    q = item.quote
    check_version(req, q)
    original(item)
    if req.data.get("digest") != item.digest:
        raise Conflict("请重新核对本次报价。")
    action = s.ChoiceField(choices=("received", *offers.DECIDED)).run_validation(
        req.data.get("action")
    )
    if item.status not in offers.OPEN or q.state != "approved" or action == item.status:
        raise Conflict("答复状态已变更，请更新报价。")
    if action in ("accepted", "received") and not current(q):
        raise Conflict("该版本不能继续确认，请联系货代重新核价。")
    data = dict(
        kind=action,
        event_on=timezone.localdate(),
        channel="portal",
        evidence=text_input(req, "note"),
        follow_on=item.follow_on if action == "received" else None,
    )
    try:
        offers.change(req, q, item, data)
    except APIException as exc:
        raise Conflict("报价跟进状态已变化，请联系货代确认。") from exc
    return dict(id=item.pk, version=q.version, status=item.status)


def visible(req, pk):
    return get_object_or_404(
        rows(req)
        .select_related("quote__customer", "quote__enquiry", "quote__rate")
        .defer("quote__enquiry__original", "quote__enquiry__body"),
        pk=positive_id(pk),
    )


class Quotes(ClientEndpoint):
    scopes = ("quotes",)

    def get(self, request, pk=None):
        if pk is not None:
            return Response(detail(request, visible(request, pk)))
        query = rows(request)
        if term := read(request.query_params, "q"):
            query = query.filter(
                Q(quote__number__icontains=term)
                | Q(quote__origin__icontains=term)
                | Q(quote__destination__icontains=term)
                | Q(quote__goods__icontains=term)
            )
        waiting = Q(
            status__in=offers.OPEN,
            quote__state="approved",
            quote__valid_until__gte=timezone.localdate(),
        )
        confirmed = Q(status="accepted") & ~Q(quote__state="void")
        return Response(
            page(
                request.query_params,
                query.order_by("-updated_at", "-pk"),
                summary,
                dict(waiting=waiting, confirmed=confirmed, closed=~waiting & ~confirmed),
            )
        )

    def post(self, request, pk=None):
        return Response(respond(request, visible(request, pk)))


class Copy(ClientEndpoint):
    scopes = ("quotes",)

    def get(self, request, pk):
        item = visible(request, pk)
        data = original(item)
        return HttpResponse(
            presentation.canonical(data),
            content_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{item.quote.number}-v{item.version_sent}.json"'
            },
        )
