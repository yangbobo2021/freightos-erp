# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Role, Scoped, check_version, require
from ..adapters import vault
from ..application import retention
from ..application.history import resources
from ..facts.models import Original
from ..report_read import consistent_read
from .evidence import describe


class Rule(serializers.Serializer):
    storage = serializers.ChoiceField(choices=("database", "files", "s3"))
    immutable = serializers.BooleanField()
    archive_days = serializers.IntegerField(allow_null=True, min_value=0, max_value=36500)
    retention_days = serializers.IntegerField(allow_null=True, min_value=1, max_value=36500)
    reason = serializers.CharField(max_length=400)


def policy_view(ws):
    rule = retention.policy(ws)
    return dict(
        storage=rule.storage,
        version=rule.version,
        immutable=rule.immutable,
        archive_days=rule.archive_days,
        retention_days=rule.retention_days,
        available=vault.enabled(),
    )


class Policy(Scoped, APIView):
    def get(self, request):
        require(request, (Role.ADMIN, Role.AUDITOR))
        return Response(policy_view(request.workspace))

    def put(self, request):
        rule = retention.policy(request.workspace)
        check_version(request, rule)
        data = Rule().run_validation(request.data)
        reason = data.pop("reason")
        retention.configure(request, rule, data, reason)
        return Response(policy_view(request.workspace))


def detail(item, rule):
    return dict(
        **describe(item),
        resource=item.resource,
        target=item.target,
        hold=item.hold,
        pending=bool(item.pending),
        pending_policy=item.pending.get("policy"),
        deadline=retention.deadline(item, rule),
        policy=rule.version,
        due=retention.due(item, rule),
        disposal=retention.preview(item, rule)
        if not item.pending and retention.eligible(item, rule)
        else None,
    )


class Retained(Scoped, APIView):
    @consistent_read
    def get(self, request, uid=None):
        require(request, (Role.ADMIN,))
        rule = retention.policy(request.workspace)
        qs = Original.objects.filter(workspace=request.workspace).defer("payload").order_by("-pk")
        if uid:
            item = get_object_or_404(qs, uid=uid)
            records = (
                item.custody.filter(workspace=request.workspace)
                .order_by("-id")
                .values("actor__username", "reason", "created_at", "action", "details")
            )
            kind = next(
                (
                    source.kind
                    for source in resources(request)
                    if source.resource == item.resource
                    and source.qs.filter(pk=item.target).exists()
                ),
                None,
            )
            return Response(
                dict(
                    **detail(item, rule),
                    source=kind,
                    events=list(records),
                )
            )
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            request.query_params.get("page", 1)
        )
        if q := request.query_params.get("q"):
            qs = qs.filter(filename__icontains=q[:256])
        if state := request.query_params.get("state"):
            options = {
                "held": qs.exclude(hold=""),
                "pending": qs.exclude(pending={}),
                "archived": qs.filter(archived_at__isnull=False, disposed_at=None),
                "active": qs.filter(archived_at=None, disposed_at=None),
                "disposed": qs.filter(disposed_at__isnull=False),
            }
            qs = options[serializers.ChoiceField(choices=tuple(options)).run_validation(state)]
        return Response(
            dict(
                count=qs.count(),
                results=[detail(item, rule) for item in qs[(page - 1) * 30 : page * 30]],
            )
        )

    def post(self, request, uid):
        rule = retention.policy(request.workspace)
        item = get_object_or_404(Original.objects.filter(workspace=request.workspace), uid=uid)
        check_version(request, item)
        if request.data.get("policy") != rule.version:
            from ..access import Conflict

            raise Conflict()
        why = serializers.CharField(max_length=400).run_validation(request.data.get("reason"))
        op = serializers.ChoiceField(
            choices=("archive", "hold", "release", "schedule", "cancel")
        ).run_validation(request.data.get("action"))
        if op == "archive":
            retention.archive(request, item, rule, why)
        elif op == "schedule":
            retention.schedule(request, item, rule, why, request.data.get("confirm"))
        elif op == "cancel":
            retention.cancel(request, item, why)
        else:
            retention.freeze(request, item, op == "hold", why)
        return Response(detail(item, rule))


class Inventory(Retained):
    http_method_names = ["get", "head", "options"]
