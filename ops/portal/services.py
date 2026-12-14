# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Customer-visible service correspondence, commercial consent and receipt."""

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers as s
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from ..access import Conflict, check_version, positive_id, record_event, revise
from ..billing.identity import key
from ..boards.freight import ensure
from ..care import flow, offers
from ..care.boards import ServiceCases
from ..care.models import ENDED, ServiceCase
from ..records import text_input
from ..sales.presentation import checksum
from .access import ClientEndpoint, permitted, require
from .destinations import label, named
from .models import ClientAccess
from .pages import page, read
from .tracking import published

RESPOND = ("waiting", "sent", "delivered")


def permitted_contact(req, c, job=None):
    j = job or c.shipment
    roles = ["service"]
    if j:
        roles.append("track")
    if c.kind == "extra":
        roles.append("extras")
    choices = named(ClientAccess.objects.filter(workspace=req.workspace), req, c.customer, j, roles)
    ensure(choices.filter(pk=c.portal_id).exists(), "请核实客户联系人的范围、单票及服务权限。")


def publish(board, c, evidence):
    permitted_contact(board.req, c)
    v = offers.current(c)
    ensure(v.state == "ready" and v.reviewer_id and not v.sent_at, "请重新确认已批服务报价。")
    digest = checksum(v.public)
    offers.deliver(
        board, c, dict(recipient=c.portal.contact + " · " + c.portal.username, evidence=evidence)
    )
    v.refresh_from_db()
    revise(v, portal_digest=digest)
    record_event(
        board.req,
        c,
        "portal_offer",
        revision=v.revision,
        digest=digest,
        access=c.portal_id,
        recipient=label(c.portal),
    )


def rows(req):
    q = ServiceCase.objects.filter(
        workspace=req.workspace, customer=req.customer, portal=req.portal, channel="portal"
    )
    if not permitted(req, "extras"):
        q = q.exclude(kind="extra")
    scope = Q(pk__in=[])
    if permitted(req, "track"):
        scope |= Q(shipment_id__in=published(req).values("pk"))
    if req.portal.scope == "account":
        scope |= Q(shipment=None)
    return q.filter(scope).select_related("shipment", "customer")


def start(req, board):
    reference = text_input(req, "reference", 120)
    kind = s.ChoiceField(choices=flow.KIND).run_validation(req.data.get("kind"))
    job = None
    if raw := req.data.get("shipment"):
        require(req, "track")
        job = get_object_or_404(published(req), pk=positive_id(raw))
        check_version(req, job)
    if kind == "extra":
        require(req, "extras")
        ensure(job, "追加服务应选择可见的单票。")
    ensure(job or req.portal.scope == "account", "请从获授权的单票提交服务申请。")
    if ServiceCase.objects.filter(
        workspace=req.workspace, customer=req.customer, reference_key=key(reference)
    ).exists():
        raise Conflict("该参考号已登记，请先核实是否为重复申请。")
    data = dict(
        customer=req.customer,
        shipment=job,
        reference=reference,
        kind=kind,
        channel="portal",
        contact=req.portal.contact,
        subject=text_input(req, "subject", 130),
        request=text_input(req, "request", 1400),
        due_on=s.DateField().run_validation(req.data.get("due_on")),
    )
    c = flow.start(board, data, portal=True)
    record_event(req, c, "client_request", reference=reference, access=req.portal.pk, kind=c.kind)
    return c


def summary(c):
    return dict(
        id=c.pk,
        number=c.number,
        version=c.version,
        kind=c.kind,
        reference=c.reference,
        shipment=dict(id=c.shipment_id, number=c.shipment.number) if c.shipment_id else None,
        subject=c.subject,
        due=c.due_on,
        created=c.created_at,
        updated=c.updated_at,
        state="pricing" if c.state in ("review", "ready") else c.state,
        action=c.state in RESPOND,
    )


def offer_data(c, v):
    ensure(v.portal_digest and v.sent_at, "请联系货代核实该版本。")
    if v.portal_digest != checksum(v.public):
        raise Conflict("服务报价校验失败，请联系货代。")
    active = c.state == "sent" and c.revision == v.revision and v.state == "sent"
    available = active
    if active:
        try:
            offers.valid(c, v)
        except APIException:
            available = False
    return dict(
        copy=v.public,
        digest=v.portal_digest,
        status=v.state,
        active=active,
        available=available,
        published=v.sent_at,
    )


def detail(req, c):
    papers = []
    if c.shipment_id and permitted(req, "documents"):
        papers = list(
            c.papers.filter(workspace=req.workspace, access=req.portal, shipment=c.shipment)
            .order_by("-pk")
            .values("id", "number", "state", "due", "kind", "revision")
        )
    proposals = c.plans.exclude(portal_digest="").filter(sent_at__isnull=False)
    messages = [
        dict(
            id=e.pk,
            at=e.created_at,
            kind=e.kind,
            client=bool(e.portal_id),
            text=e.message,
            decision=e.facts.get("decision"),
            revision=e.facts.get("revision"),
        )
        for e in c.history.exclude(message="").order_by("-pk")
    ]
    return dict(
        **summary(c),
        papers=papers,
        request=c.request,
        messages=messages,
        offers=[offer_data(c, v) for v in proposals],
        delivered=c.delivered_at if c.state in ("delivered", "confirming", "done") else None,
        resolved=c.resolved_at,
        open=c.state not in ENDED,
    )


def decision(req, board, c, note):
    require(req, "extras")
    ensure(c.kind == "extra" and c.state == "sent", "请核对待决定的服务报价。")
    v = offers.current(c)
    data = offer_data(c, v)
    if (
        not data["active"]
        or req.data.get("digest") != v.portal_digest
        or str(req.data.get("revision")) != str(v.revision)
    ):
        raise Conflict("请重新核对当前报价版本。")
    answer = s.ChoiceField(choices=("accept", "decline", "change")).run_validation(
        req.data.get("decision")
    )
    if answer == "accept" and not data["available"]:
        raise Conflict("报价条件已变化，请联系货代改报。")
    offers.answer(board, c, dict(evidence=note, revision=v.revision, decision=answer))


def respond(req, c, board):
    check_version(req, c)
    ensure(c.state not in ENDED, "本次服务已结束。")
    act = s.ChoiceField(
        choices=("message", "reply", "decide", "accept", "dispute", "withdraw")
    ).run_validation(req.data.get("action"))
    note = text_input(req, "note", 300 if act in ("decide", "withdraw") else 900)
    if act == "decide":
        decision(req, board, c, note)
    elif act == "reply":
        ensure(c.state == "waiting", "当前没有待答问题。")
        flow.move(board, c, "new", "reply", note, message=note)
    elif act == "withdraw":
        ensure(c.state in ("new", "waiting") and not c.revision, "办理中请联系货代。")
        flow.move(board, c, "void", "void", note, message=note)
    elif act in ("dispute", "accept"):
        ensure(c.state == "delivered" and c.delivered_at, "当前没有待验收结果。")
        accepted = act == "accept"
        flow.move(
            board,
            c,
            "confirming" if accepted else "disputed",
            "client_accept" if accepted else "dispute",
            note,
            message=note,
            at=c.delivered_at.isoformat(),
        )
    else:
        flow.event(board, c, "message", c.number, message=note)
        revise(c)
    record_event(
        req,
        c,
        "service_" + act,
        access=c.portal_id,
        event=c.history.first().pk,
        revision=c.revision,
    )
    return c


class Services(ClientEndpoint):
    scopes = ("service",)

    def get(self, request, pk=None):
        q = rows(request)
        if pk is not None:
            return Response(detail(request, get_object_or_404(q, pk=positive_id(pk))))
        data = request.query_params
        if j := data.get("job"):
            require(request, "track")
            q = q.filter(shipment=get_object_or_404(published(request), pk=positive_id(j)))
        if term := read(data, "q"):
            q = q.filter(
                Q(number__icontains=term)
                | Q(reference__icontains=term)
                | Q(subject__icontains=term)
                | Q(shipment__number__icontains=term)
            )
        if kind := read(data, "kind", flow.KIND):
            q = q.filter(kind=kind)
        return Response(
            page(
                data,
                q.order_by("-updated_at", "-pk"),
                summary,
                dict(
                    action=Q(state__in=RESPOND), open=~Q(state__in=ENDED), closed=Q(state__in=ENDED)
                ),
            )
        )

    def post(self, request, pk=None):
        board = ServiceCases(request)
        c = (
            respond(request, get_object_or_404(rows(request), pk=positive_id(pk)), board)
            if pk is not None
            else start(request, board)
        )
        return Response(
            dict(id=c.pk, number=c.number, version=c.version), status=200 if pk else 201
        )
