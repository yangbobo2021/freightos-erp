# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Count
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from ..access import Conflict, positive_id, record_event, revise
from ..air.common import PLANNING
from ..documents import download
from ..models import Audit
from ..records import ReadRecords, text_input
from ..report_read import consistent_read
from . import intake, matching, reading, review
from .models import CarrierNotice


def brief(item):
    return dict(
        id=item.pk,
        number=item.number,
        version=item.version,
        mode=item.mode,
        state=item.state,
        subject=item.subject,
        filename=item.filename,
        sender=item.sender,
        owner=item.owner_id,
        owner_name=item.owner.user.first_name or item.owner.user.username,
        author=item.creator.user.username,
        created_at=item.created_at,
        updated_at=item.updated_at,
        due_on=item.due_on,
        late=item.due_on < timezone.localdate() and item.state == "open",
        applied=item.changes,
    )


class NoticeList(serializers.BaseSerializer):
    def to_representation(self, item):
        return brief(item)


def history(item):
    return [
        dict(
            action=e.action,
            actor=e.user.get_username() if e.user else "",
            at=e.created_at,
            detail=e.changes,
        )
        for e in Audit.objects.filter(
            workspace_id=item.workspace_id, resource="carriernotice", target=item.pk
        )
        .order_by("-id")
        .select_related("user")[:100]
    ]


def open_notice(item):
    if item.state != "open":
        raise Conflict("此承运通知已处理，请核对历史记录。")


class Notices(ReadRecords):
    queryset = CarrierNotice.objects.all()
    serializer_class = NoticeList
    write_roles = PLANNING
    search_fields = ("number", "subject", "sender", "filename")
    filters = {"mode": "mode", "state": "state", "owner": "owner_id"}
    order = ("state", "due_on", "-id")

    def get_queryset(self):
        queryset = (
            intake.visible(self.request)
            .select_related("owner__user", "creator__user")
            .annotate(changes=Count("actions"))
        )
        if self.action == "list":
            queryset = queryset.defer("data", "sections")
        return queryset.order_by(*self.order)

    def create(self, request):
        notice, new = intake.register(request)
        return Response(
            dict(id=notice.pk, number=notice.number, version=notice.version, duplicate=not new),
            status=201 if new else 200,
        )

    @consistent_read
    def retrieve(self, request, pk=None):
        item = self.get_object()
        intake.ensure_source(item)
        data = reading.inspect(item.sections, item.mode)
        search = matching.filters(request.query_params)
        candidates = matching.options(item, data, search)
        return Response(
            {
                **brief(item),
                "checksum": item.checksum,
                "reason": item.reason,
                "sections": item.sections,
                "facts": data,
                "options": candidates,
                "history": history(item),
                "actions": review.actions(item),
            }
        )

    @action(detail=True)
    @consistent_read
    def compare(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        selection = matching.filters(request.query_params)
        _, result = review.selection(
            item, selection, positive_id(request.query_params.get("target"))
        )
        return Response(dict(version=item.version, **result))

    @action(detail=True, methods=["post"])
    def preview(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        return Response(review.preview(request, item))

    @action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        return Response(review.apply(request, item), status=201)

    @action(detail=True)
    def original(self, request, pk=None):
        item = self.get_object()
        intake.ensure_source(item)
        return download(item)

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        item = self.get_object()
        op = serializers.ChoiceField(
            choices=("dismiss", "finish", "reopen", "assign")
        ).run_validation(request.data.get("operation"))
        reason = text_input(request, "reason", 300)
        fields, changes = {}, {}
        if op == "reopen":
            if item.state == "open":
                raise Conflict("承运通知已经在待核对列表。")
            fields["state"] = "open"
        else:
            open_notice(item)
            if op == "assign":
                from ..models import Membership

                assigned = (
                    Membership.objects.filter(
                        workspace=request.workspace,
                        active=True,
                        role__in=intake.roles(item.mode),
                        pk=positive_id(request.data.get("owner")),
                    )
                    .select_related("user")
                    .first()
                )
                if not assigned:
                    raise Conflict("请选择有权处理该运输方式的在岗成员。")
                due = serializers.DateField().run_validation(request.data.get("due_on"))
                fields.update(owner=assigned, due_on=due)
                changes.update(owner=assigned.user.username, due_on=due)
            else:
                if (op == "finish") != bool(item.changes):
                    raise Conflict("请按实际变更情况结束或归档承运通知。")
                fields["state"] = "posted" if item.changes else "dismissed"
        revise(item, reason=reason, **fields)
        record_event(request, item, op, reason=reason, **changes)
        return Response(dict(id=item.pk, version=item.version, state=item.state))
