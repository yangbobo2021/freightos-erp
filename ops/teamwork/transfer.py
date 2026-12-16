# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Plan reassignment of named duties without rewriting authorship or moving any money."""

import hashlib
import json
from collections import defaultdict

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import LEADS, STAFF, Conflict, Scoped, next_number, record_event, require, revise
from ..report_read import consistent_read
from ..sales import service
from .duties import order
from .models import DutyTransfer
from .roster import PAGE, Office, Options, person


def identifier(**kw):
    return serializers.IntegerField(min_value=1, max_value=2**63 - 1, **kw)


class Choice(serializers.Serializer):
    kind = serializers.CharField(max_length=24)
    id = identifier()
    version = identifier()


class Plan(serializers.Serializer):
    previous = identifier()
    recipient = identifier(required=False)
    items = Choice(many=True, allow_empty=False, max_length=100)
    reason = serializers.CharField(max_length=400, required=False)
    digest = serializers.RegexField("^[a-f0-9]{64}$", required=False)


def encode(data):
    return json.dumps(
        data, cls=DjangoJSONEncoder, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )


def project(office, source, items):
    selected = defaultdict(dict)
    for row in items:
        group = selected[row["kind"]]
        if row["id"] in group:
            raise ValidationError("同一条在办工作不能重复交接。")
        group[row["id"]] = row["version"]
    rows = []
    roles = set(STAFF)
    for key, ids in sorted(selected.items()):
        reg = office.desks.get(key)
        if not reg or reg.group != "direct":
            raise ValidationError("请通过团队分派或原业务流程办理这项工作。")
        roles.intersection_update(reg.roles)
        for row in reg.values(source["id"], ids):
            if row["version"] != ids[row["pk"]]:
                raise Conflict("负责人、在办进度或记录版本已变化，请刷新清单。")
            rows.append(reg.entry(row, source, office.reviewers, office.today))
    if len(rows) != len(items):
        raise Conflict("负责人、在办进度或记录版本已变化，请刷新清单。")
    return sorted(rows, key=order), roles


def write(req, desk, rows, client, reason):
    changes = defaultdict(dict)
    for item in rows:
        changes[item["kind"]][item["id"]] = item["version"]
    for kind, selection in changes.items():
        reg = desk.desks[kind]
        sources = reg.owned(client.previous_id).in_bulk(list(selection))
        if set(sources) != set(selection):
            raise Conflict()
        for key, item in sources.items():
            if item.version != selection[key]:
                raise Conflict()
            if kind == "sale":
                service.activity(
                    req, item, dict(owner=client.recipient, kind="handover", evidence=reason)
                )
            else:
                revise(item, owner=client.recipient)
                if kind == "rfq":
                    from ..rfq.actions import log

                    log(
                        req,
                        item.enquiry,
                        "assign",
                        reason,
                        before=client.previous_id,
                        after=client.recipient_id,
                    )
            record_event(
                req,
                item,
                "duty_owner",
                client.number,
                previous=client.previous_id,
                recipient=client.recipient_id,
                transfer=client.pk,
                version=item.version,
            )
    record_event(
        req,
        client,
        "duty_transfer",
        client.number,
        previous=client.previous_id,
        recipient=client.recipient_id,
        count=len(rows),
        reason=reason,
    )


def header(change):
    snapshot = change.evidence
    return dict(
        id=change.pk,
        number=change.number,
        created_at=change.created_at,
        actor=snapshot["actor"],
        previous=snapshot["previous"],
        recipient=snapshot["recipient"],
        count=len(snapshot["items"]),
        reason=change.reason,
    )


def propose(req, commit):
    form = Plan(data=req.data)
    form.is_valid(raise_exception=True)
    payload = form.validated_data
    desk = Office(req.workspace)
    source = desk.get(payload["previous"])
    rows, roles = project(desk, source, payload["items"])
    people = desk.candidates(source["id"], roles, len(rows))
    preferred = next((c["id"] for c in people if not c["away"]), None)
    target = payload.get("recipient", preferred)
    recipient = next((c for c in people if c["id"] == target), None)
    if payload.get("recipient") and not recipient:
        raise Conflict("接手人不具备这批工作的办理条件，请重新选择。")
    stamp = dict(
        actor=person(req.member, req.workspace),
        previous=source,
        day=desk.today,
        recipient=recipient,
        recommended=preferred,
        items=rows,
        workspace=req.workspace.pk,
    )
    digest = hashlib.sha256(encode(dict(stamp, people=people)).encode()).hexdigest()
    if not commit:
        return dict(**stamp, candidates=people, digest=digest)
    if not payload.get("recipient") or not recipient or not payload.get("reason"):
        raise ValidationError("请确认接手人并填写交接依据。")
    if digest != payload.get("digest"):
        raise Conflict("交接清单、岗位或接手人的工作量已有变化，请重新预览。")
    change = DutyTransfer.objects.create(
        workspace=req.workspace,
        number=next_number(req.workspace, "DX"),
        previous_id=source["id"],
        recipient_id=target,
        supervisor=req.member,
        reason=payload["reason"],
        evidence=json.loads(encode(dict(stamp, digest=digest))),
    )
    write(req, desk, rows, change, change.reason)
    return header(change)


class Roster(Scoped, APIView):
    @consistent_read
    def get(self, request, pk=None):
        require(request, LEADS)
        desk = Office(request.workspace)
        return Response(desk.roster() if pk is None else desk.selected(pk, request.query_params))


class Preview(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request):
        require(request, LEADS)
        return Response(propose(request, False))


class Transfers(Scoped, APIView):
    write_roles = LEADS

    def post(self, request):
        return Response(propose(request, True), status=201)

    @consistent_read
    def get(self, request):
        require(request, LEADS)
        form = Options(data=request.query_params)
        form.is_valid(raise_exception=True)
        start = (form.validated_data["page"] - 1) * PAGE
        records = DutyTransfer.objects.filter(workspace=request.workspace).order_by("-pk")
        if member := request.query_params.get("member"):
            from ..access import positive_id

            key = positive_id(member)
            records = records.filter(Q(previous_id=key) | Q(recipient_id=key))
        if text := form.validated_data["q"]:
            records = records.filter(Q(number__icontains=text) | Q(reason__icontains=text))
        return Response(
            dict(count=records.count(), results=[header(c) for c in records[start : start + PAGE]])
        )


class Evidence(Scoped, APIView):
    def get(self, request, pk):
        require(request, LEADS)
        c = get_object_or_404(DutyTransfer, workspace=request.workspace, pk=pk)
        return Response(
            dict(**header(c), items=c.evidence["items"], recommended=c.evidence["recommended"])
        )
