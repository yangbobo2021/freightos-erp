# SPDX-FileCopyrightText: 2026 yangbobo2021
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import STAFF, Conflict, Scoped, positive_id
from ..actions import service
from ..actions.definition import check_keys
from . import commands


class ProposalInput(s.Serializer):
    action = s.CharField(max_length=96)
    channel = s.ChoiceField(choices=("human", "ai", "workflow", "api"), default="api")
    target = s.IntegerField(min_value=1, max_value=2**63 - 1, allow_null=True, default=None)
    version = s.IntegerField(min_value=1, max_value=2**31 - 1, allow_null=True, default=None)
    arguments = s.DictField(default=dict)
    purpose = s.CharField(max_length=600, allow_blank=True, default="")


def parse(data):
    form = ProposalInput()
    check_keys(data, form.fields)
    return form.run_validation(data)


class Commands(Scoped, APIView):
    def get(self, request):
        p = request.query_params
        if code := p.get("action"):
            command = commands.lookup(request, code)
            return Response(
                commands.form(
                    request, command, positive_id(p["target"]) if p.get("target") else None
                )
            )
        return Response(
            [
                cmd.public()
                for cmd in commands.for_member(request)
                if not p.get("kind") or p["kind"] == cmd.kind
            ]
        )


class Preview(Scoped, APIView):
    write_roles = STAFF
    use_receipts = False

    def post(self, request):
        values = parse(request.data)
        command = commands.lookup(request, values["action"])
        key = request.headers.get("Idempotency-Key")
        if key is not None:
            key = s.UUIDField().run_validation(key)
        proposal = service.propose(request, command, values, commands.run, key=key)
        return Response(service.describe(proposal), status=201)


class Proposed(Scoped, APIView):
    write_roles = STAFF
    use_receipts = False

    def get(self, request, uid):
        plan = service.load(request, uid)
        from .threads import changed, for_plan

        commands.lookup(request, plan.action)
        thread = for_plan(request, plan)
        return Response(
            dict(**service.describe(plan), sources_changed=changed(request, thread, plan))
        )

    def post(self, request, uid):
        plan = service.load(request, uid)
        from .threads import changed, completed, for_plan

        command = commands.lookup(request, plan.action)
        thread = for_plan(request, plan)
        was_open = plan.status == "proposed"
        if request.data.get("cancel") is True:
            check_keys(request.data, ("cancel", "reason"))
            reason = s.CharField(max_length=300).run_validation(request.data.get("reason"))
            service.withdraw(request, plan, reason)
        else:
            check_keys(request.data, ("confirm", "fingerprint"))
            if request.data.get("confirm") is not True:
                raise ValidationError("请确认当前预览内容后再办理。")
            if changed(request, thread, plan):
                raise Conflict("相关业务或办理影响已变化，请重新预览。")
            service.execute(request, plan, command, request.data.get("fingerprint"), commands.run)
        if thread and was_open:
            completed(request, thread, plan, command)
        return Response(
            dict(**service.describe(plan), thread_version=thread.version if thread else None)
        )
