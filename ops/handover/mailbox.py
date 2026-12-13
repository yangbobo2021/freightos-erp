# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    LEADS,
    OPERATIONS,
    Conflict,
    Scoped,
    check_version,
    next_number,
    positive_id,
    record_event,
    require,
    revise,
)
from .authority import READERS, describe, links, require_active, status
from .models import ExchangeHouse, OfficeTransfer
from .projection import digest, validated, verify
from .views import evidence

REASONS = ("party", "cargo", "route", "duplicate", "scope", "missing", "other")


def visible(w):
    return OfficeTransfer.objects.filter(
        Q(workspace=w) | Q(link__destination=w, released__isnull=False)
    ).select_related(
        "link__workspace",
        "link__recipient_agent",
        "link__destination",
        "link__sender_agent",
        "author__user",
        "reviewer__user",
        "workspace",
    )


def locked(req, pk, incoming=False):
    """Both sides take the grant lock first, even when a different office owns the packet."""
    w = req.workspace
    qs = visible(w)
    qs = qs.filter(link__destination=w) if incoming else qs.filter(workspace=w)
    pk = positive_id(pk)
    link_id = get_object_or_404(qs.values("link_id"), pk=pk)["link_id"]
    link = get_object_or_404(links(True), pk=link_id)
    item = get_object_or_404(qs.select_for_update(of=("self",)), link=link, pk=pk)
    item.link = link
    check_version(req, item)
    return item


def detail(req, x, full=False):
    out = x.workspace_id == req.workspace.pk
    org = x.link.received if out else x.link.opened
    result = {
        "id": x.pk,
        "version": x.version,
        "number": x.number,
        "state": x.state,
        "revision": x.revision,
        "current": x.current,
        "peer": org["office"],
        "mode": x.mode,
        "reference": x.reference,
        "size": x.size,
        "direction": "out" if out else "in",
        "released": x.released,
        "answered": x.answered,
        "receipt": x.receipt,
        "result": x.result,
        "active": status(x.link) == "active",
    }
    if not full:
        return result
    if x.digest != digest(x):
        raise Conflict("交接摘要校验不一致，请联系原发件机构。")
    if "documents" in x.payload:
        from .files import replies

        result["files"] = replies(x, out)
    prior = x.previous_id
    after = x.successors.filter(released__isnull=False).values_list("pk", flat=True).first()
    result.update(
        data=x.payload,
        digest=x.digest,
        previous=prior,
        next=after,
        connection=describe(x.link, req.workspace),
    )
    if x.state == "accepted" and "progress" in x.payload["fields"]:
        from .progress import feedback

        result["progress"] = feedback(req, x, out)
    if out:
        result.update(
            author=x.author.user.get_username(),
            reviewer=x.reviewer.user.get_username() if x.reviewer_id else "",
            own=x.author.user_id == req.user.pk,
            source=x.shipment_id or x.consol_id,
            local=list(x.houses.order_by("position").values_list("source_id", flat=True)),
        )
    else:
        result["local"] = list(x.houses.order_by("position").values_list("arrival_id", flat=True))
        if x.state == "accepted":
            result["arrival"] = x.arrival.record
    return result


class Mailbox(Scoped, APIView):
    write_roles = OPERATIONS

    def get(self, request):
        require(request, READERS)
        w = request.workspace
        direction = serializers.ChoiceField(choices=["in", "out"]).run_validation(
            request.query_params.get("direction", "in")
        )
        outgoing = direction == "out"
        qs = visible(w)
        qs = qs.filter(workspace=w) if outgoing else qs.filter(link__destination=w)
        if q := request.query_params.get("q", "").strip()[:100]:
            peer = (
                Q(payload__to__name__icontains=q)
                if outgoing
                else Q(payload__from__name__icontains=q)
            )
            if not outgoing:
                peer |= Q(houses__arrival__number__icontains=q, houses__arrival__workspace=w)
            qs = qs.filter(
                Q(reference__icontains=q)
                | Q(number__icontains=q)
                | Q(receipt__icontains=q)
                | peer
                | Q(houses__source__number__icontains=q)
            ).distinct()
        if value := request.query_params.get("state"):
            qs = qs.filter(state=value)
        if value := request.query_params.get("shipment"):
            path = "houses__source_id" if outgoing else "houses__arrival_id"
            qs = qs.filter(**{path: positive_id(value)})
        if value := request.query_params.get("link"):
            qs = qs.filter(link_id=positive_id(value))
        if request.query_params.get("pending"):
            qs = qs.filter(state="draft") if outgoing else qs.filter(current=True, state="sent")
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            request.query_params.get("page", 1)
        )
        return Response(
            {
                "count": qs.count(),
                "results": [
                    detail(request, x)
                    for x in qs.order_by("-updated_at", "-pk")[(page - 1) * 30 : page * 30]
                ],
            }
        )

    def post(self, request):
        w = request.workspace
        link, record, jobs, payload, basis, prior = validated(request)
        x = OfficeTransfer(
            workspace=w,
            link=link,
            number=next_number(w, "TX"),
            mode=record.mode,
            reference=record.number,
            size=len(jobs),
            payload=payload,
            basis=basis,
            author=request.member,
            previous=prior,
            revision=prior.revision + 1 if prior else 1,
            **{payload["kind"]: record},
        )
        x.digest = digest(x)
        x.save()
        ExchangeHouse.objects.bulk_create(
            [ExchangeHouse(transfer=x, source=j, position=i) for i, j in enumerate(jobs, 1)]
        )
        record_event(
            request,
            x,
            "transfer_prepared",
            link=link.pk,
            reference=x.reference,
            scope=payload["fields"],
            digest=x.digest,
            previous=x.previous_id,
        )
        return Response(detail(request, x, True), status=201)


class Item(Scoped, APIView):
    def get(self, request, pk):
        require(request, READERS)
        return Response(
            detail(request, get_object_or_404(visible(request.workspace), pk=positive_id(pk)), True)
        )


def publish(req, x, proof):
    require(req, LEADS)
    if x.state != "draft" or x.author.user_id == req.user.pk:
        raise Conflict("请由另一位主管核准尚未发布的交接。")
    if x.digest != req.data.get("digest"):
        raise Conflict("请逐项核对将要发布的交接内容。")
    if x.basis.get("packs") and req.data.get("files_reviewed") is not True:
        raise Conflict("请核对电子原件中的全部内容并确认对外提供范围。")
    verify(x)
    if x.previous_id:
        revise(x.previous, current=False)
    revise(x, current=True, state="sent", reviewer=req.member, released=timezone.now())
    if x.basis.get("packs"):
        from .files import deliver

        deliver(req, x)
    record_event(req, x, "transfer_published", digest=x.digest, review=proof, revision=x.revision)


class Act(Scoped, APIView):
    write_roles = OPERATIONS

    def post(self, request, pk, decision):
        x = locked(request, pk, incoming=decision == "return")
        proof = evidence(request)
        now = timezone.now()
        if decision == "publish":
            publish(request, x, proof)
        elif decision == "discard" and x.state == "draft":
            if x.author_id != request.member.pk:
                require(request, LEADS)
            revise(x, state="void")
            record_event(request, x, "transfer_discarded", reason=proof)
        elif decision == "recall" and x.current and x.state == "sent":
            require(request, LEADS)
            revise(x, state="recalled", answered=now)
            record_event(request, x, "transfer_recalled", reason=proof)
        elif decision == "return" and x.current and x.state == "sent":
            require_active(x.link)
            result = serializers.ChoiceField(choices=REASONS).run_validation(
                request.data.get("result")
            )
            revise(
                x,
                state="returned",
                answered=now,
                result=result,
                receipt=next_number(request.workspace, "RX"),
            )
            record_event(
                request,
                x,
                "transfer_returned",
                x.receipt,
                result=result,
                basis=proof,
                digest=x.digest,
            )
        else:
            raise Conflict("当前版本不可执行此操作。")
        return Response(detail(request, x, True))
