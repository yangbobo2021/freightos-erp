# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    LEADS,
    Conflict,
    Scoped,
    check_version,
    next_number,
    record_event,
    require,
    revise,
)
from .authority import (
    READERS,
    Invite,
    Scope,
    account,
    agent,
    choice,
    describe,
    for_office,
    invitation,
    status,
)
from .models import OfficeLink


def evidence(request):
    return serializers.CharField(min_length=3, max_length=500).run_validation(
        request.data.get("evidence")
    )


class Links(Scoped, APIView):
    write_roles = LEADS

    def get(self, request):
        require(request, READERS)
        w = request.workspace
        lead = request.member.role in LEADS
        qs = for_office(w).order_by("-updated_at", "-pk")
        if not lead:
            qs = qs.filter(state__in=["active", "closed"])
        if direction := request.query_params.get("direction"):
            direction = serializers.ChoiceField(choices=["in", "out"]).run_validation(direction)
            qs = qs.filter(workspace=w) if direction == "out" else qs.filter(destination=w)
        if q := request.query_params.get("q", "").strip()[:100]:
            qs = qs.filter(
                Q(workspace=w)
                & (
                    Q(number__icontains=q)
                    | Q(target__icontains=q)
                    | Q(recipient_agent__name__icontains=q)
                    | Q(received__office__name__icontains=q)
                )
                | Q(destination=w)
                & (
                    Q(alias__icontains=q)
                    | Q(opened__office__code__icontains=q)
                    | Q(opened__office__name__icontains=q)
                    | Q(sender_agent__name__icontains=q)
                )
            )
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            request.query_params.get("page", 1)
        )
        return Response(
            {
                "count": qs.count(),
                "results": [describe(link, w, lead) for link in qs[(page - 1) * 30 : page * 30]],
            }
        )

    def post(self, request):
        form = Invite(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        here = request.workspace
        if not here.code or here.code == d["target"]:
            raise ValidationError({"target": "请先设置本机构代码，并使用不同的对方代码。"})
        if d["until"] < timezone.localdate():
            raise ValidationError({"until": "授权不能在开始前到期。"})
        p = agent(request, d["agent"], d["country"])
        link = OfficeLink.objects.create(
            workspace=here,
            number=next_number(here, "XL"),
            recipient_agent=p,
            opened=account(here, p),
            target=d["target"],
            country=d["country"],
            kind=d["kind"],
            offer=choice(d),
            until=d["until"],
            claim_by=timezone.now() + timedelta(days=7),
        )
        record_event(
            request,
            link,
            "link_opened",
            target_code=link.target,
            country=link.country,
            offer=link.offer,
            agent=p.pk,
            until=link.until,
            kind=link.kind,
        )
        return Response(describe(link, here, True), status=201)


class CheckInvitation(Scoped, APIView):
    readonly_post = True

    def post(self, request):
        require(request, LEADS)
        return Response(describe(invitation(request), request.workspace, preview=True))


class Join(Scoped, APIView):
    write_roles = LEADS

    def post(self, request):
        link = invitation(request, lock=True)
        check_version(request, link)
        form = Scope(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        accepted = choice(d)
        if any(set(v) - set(link.offer[k]) for k, v in accepted.items()):
            raise ValidationError("只能缩小邀请中的授权范围。")
        here = request.workspace
        p = agent(request, d["agent"], link.workspace.country)
        proof = evidence(request)
        revise(
            link,
            destination=here,
            received=account(here, p),
            alias=next_number(here, "XL"),
            sender_agent=p,
            state="review",
            accepted=accepted,
        )
        record_event(
            request,
            link,
            "link_joined",
            link.alias,
            peer=link.opened["office"],
            agent=p.pk,
            accepted=accepted,
            evidence=proof,
        )
        return Response(describe(link, here, True))


class LinkAction(Scoped, APIView):
    write_roles = LEADS

    def post(self, request, pk, decision):
        w = request.workspace
        link = get_object_or_404(for_office(w, lock=True), pk=pk)
        check_version(request, link)
        proof = evidence(request)
        if decision == "confirm":
            if link.workspace_id != w.pk or status(link) != "review":
                raise Conflict("只有发件方能核准待审的授权。")
            revise(link, state="active")
            record_event(
                request,
                link,
                "link_confirmed",
                peer=link.received["office"],
                accepted=link.accepted,
                evidence=proof,
            )
        elif decision == "close" and link.state != "closed":
            revise(link, state="closed")
            record_event(
                request,
                link,
                "link_closed",
                link.number if w.pk == link.workspace_id else link.alias,
                evidence=proof,
            )
        else:
            raise Conflict("授权当前不可变更。")
        return Response(describe(link, w, True))
