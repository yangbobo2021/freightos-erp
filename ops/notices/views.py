# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Count
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from .. import vision
from ..access import Conflict, check_version, positive_id, record_event, require, revise
from ..air.common import PLANNING
from ..documents import download
from ..models import Audit
from ..reading.commit import finish
from ..records import ReadRecords, text_input
from ..report_read import consistent_read
from . import intake, matching, movements, podai, proofs, reading, review, scan, vessel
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


def schedule(item):
    open_notice(item)
    if item.mode == "pod":
        raise serializers.ValidationError("请先核对来件的运输方式。")


class Notices(ReadRecords):
    queryset = CarrierNotice.objects.all()
    serializer_class = NoticeList
    throttle_scope = "ai"
    write_roles = PLANNING
    search_fields = ("number", "subject", "sender", "filename")
    filters = {"mode": "mode", "state": "state", "owner": "owner_id"}
    order = ("state", "due_on", "-id")

    def get_queryset(self):
        queryset = (
            intake.visible(self.request)
            .select_related("owner__user", "creator__user")
            .annotate(
                changes=Count("actions", distinct=True)
                + Count("calls", distinct=True)
                + Count("proofs", distinct=True)
            )
        )
        if self.action == "list":
            queryset = queryset.defer("data", "sections")
        return queryset.order_by(*self.order)

    def create(self, request):
        from ..reading.intake import trace

        notice, new = intake.register(request)
        if new:
            trace(request, notice.mode, notice)
        return Response(
            dict(id=notice.pk, number=notice.number, version=notice.version, duplicate=not new),
            status=201 if new else 200,
        )

    @consistent_read
    def retrieve(self, request, pk=None):
        item = self.get_object()
        intake.ensure_source(item)
        pod = None
        if item.mode == "pod":
            pod = proofs.describe(request, item)
            data = dict(refs=[], fields=[], warnings=pod["flags"], alerts=[])
            candidates = dict(
                results=[], count=0, limited=False, unmatched=[], multiple=[], overflow=False
            )
        else:
            data = reading.inspect(item.sections, item.mode)
            search = matching.filters(request.query_params)
            candidates = matching.options(item, data, search)
        return Response(
            {
                **brief(item),
                "checksum": item.checksum,
                "can_scan": item.state == "open" and not item.changes and vision.enabled(),
                "reason": item.reason,
                "sections": item.sections,
                "facts": data,
                "options": candidates,
                "history": history(item),
                "actions": review.actions(request, item),
                "pod": pod,
                "vessel": None if pod else vessel.suggestion(item, data),
                "calls": movements.history(request, item),
            }
        )

    @action(detail=True)
    @consistent_read
    def compare(self, request, pk=None):
        item = self.get_object()
        schedule(item)
        selection = matching.filters(request.query_params)
        _, result = review.selection(
            request.workspace, item, selection, positive_id(request.query_params.get("target"))
        )
        return Response(dict(version=item.version, **result))

    @action(detail=True, methods=["post"])
    def preview(self, request, pk=None):
        item = self.get_object()
        schedule(item)
        return Response(review.preview(request, item))

    @action(detail=True, methods=["post"])
    def apply(self, request, pk=None):
        item = self.get_object()
        schedule(item)
        return Response(review.apply(request, item), status=201)

    @action(
        detail=True,
        methods=["post"],
        url_path="read-pod",
        readonly_post=True,
        throttle_classes=[ScopedRateThrottle],
    )
    def read_pod(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        proofs.ensure(request, item)
        return Response(podai.extract(self, request, item))

    @action(detail=True, methods=["post"], url_path="check-pod")
    def check_pod(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        return Response(proofs.preview(request, item))

    @action(detail=True, methods=["post"], url_path="confirm-pod")
    def confirm_pod(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        return Response(proofs.confirm(request, item), status=201)

    @action(detail=True, methods=["post"], url_path="check-call")
    def check_call(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        return Response(movements.check(request, item))

    @action(detail=True, methods=["post"], url_path="confirm-call")
    def confirm_call(self, request, pk=None):
        item = self.get_object()
        open_notice(item)
        return Response(movements.confirm(request, item), status=201)

    @action(detail=True)
    def original(self, request, pk=None):
        item = self.get_object()
        intake.ensure_source(item)
        return download(item)

    @action(
        detail=True, methods=["post"], readonly_post=True, throttle_classes=[ScopedRateThrottle]
    )
    def scan(self, request, pk=None):
        # Run local OCR outside the company write lock, then recheck access,
        # original and version before adding text to this notice.
        item = self.get_object()
        check_version(request, item)
        open_notice(item)
        index, section = scan.extract(item, request.data.get("section"))
        with finish(request):
            fresh = self.get_object()
            check_version(request, fresh)
            open_notice(fresh)
            intake.ensure_source(fresh)
            if fresh.checksum != item.checksum or fresh.sections != item.sections or fresh.changes:
                raise Conflict()
            fresh.sections[index] = section
            revise(fresh, sections=fresh.sections)
            record_event(
                request,
                fresh,
                "scan",
                section=index,
                checksum=section["checksum"],
                engine=section["engine"],
                digest=section["digest"],
                scanned=section["scanned"],
                pages=section["pages"],
            )
            return Response(dict(id=fresh.pk, version=fresh.version))

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        item = self.get_object()
        op = serializers.ChoiceField(
            choices=("dismiss", "finish", "reopen", "assign", "reroute")
        ).run_validation(request.data.get("operation"))
        reason = text_input(request, "reason", 300)
        fields, changes = {}, {}
        if op == "reopen":
            if item.state == "open":
                raise Conflict("承运通知已经在待核对列表。")
            fields["state"] = "open"
        else:
            open_notice(item)
            if op == "reroute":
                mode = serializers.ChoiceField(choices=("air", "ocean", "pod")).run_validation(
                    request.data.get("mode")
                )
                require(request, intake.roles(mode))
                if item.changes or mode == item.mode:
                    raise Conflict("仅待核对且没有变更记录的来件可以改分到另一种运输方式。")
                fields.update(mode=mode, owner=request.member)
                changes.update(previous=item.mode, mode=mode, owner=request.member.user.username)
            elif op == "assign":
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
