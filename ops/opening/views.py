# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Workspace-scoped cutover records. File review is read-only until submission."""

import io

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..access import FINANCE, LEADS, OPERATIONS, Scoped, positive_id, require
from ..imports import blank_table
from ..models import Role, Shipment
from ..records import ReadRecords
from ..report_read import consistent_read
from . import balances, evidence, intake, jobs, posting
from .models import OpeningBatch, OpeningReturn


def summary(item, request):
    mine = item.preparer_id == request.member.pk
    can_act = item.state == "pending" and request.member.role != Role.AUDITOR
    return dict(
        id=item.pk,
        number=item.number,
        version=item.version,
        state=item.state,
        created_at=item.created_at,
        preparer=item.preparer.user.username,
        reviewer=item.reviewer.user.username if item.reviewer_id else "",
        comment=item.comment,
        decided_at=item.decided_at,
        can_decide=can_act
        and not mine
        and (getattr(item, "kind", "") != "shipments" or request.member.role in LEADS),
        can_withdraw=can_act and mine,
    )


class Batch(serializers.BaseSerializer):
    def to_representation(self, item):
        return dict(
            **summary(item, self.context["request"]),
            kind=item.kind,
            system=item.system,
            source_name=item.source_name,
            checksum=item.checksum,
            digest=item.digest,
            summary=item.summary,
            cutoff=item.cutoff,
            evidence=item.evidence,
        )


class Preview(Scoped, APIView):
    handler = balances
    roles = FINANCE
    readonly_post = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "intake"

    def post(self, request):
        require(request, self.roles)
        return Response(intake.inspect(request, self.handler).public(request))


class Batches(ReadRecords):
    handler = balances
    queryset = OpeningBatch.objects.select_related("preparer__user", "reviewer__user")
    serializer_class = Batch
    write_roles = FINANCE
    read_roles = (*FINANCE, Role.AUDITOR)
    search_fields = ("number", "system", "evidence", "source_name")
    filters = {"state": "state"}

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require(request, self.read_roles)

    def get_queryset(self):
        q = super().get_queryset().filter(kind=self.handler.KIND)
        if self.detail:
            return q
        if self.request.query_params.get("q"):
            more = (
                ("origins__external",)
                if self.handler == jobs
                else ("balances__external", "balances__invoice")
            )
            self.search_fields = (*type(self).search_fields, *more)
            q = q.distinct()
        return q.defer("data", "rows")

    @action(detail=False, methods=["get"])
    def template(self, request):
        handler = self.handler
        if hasattr(handler, "template"):
            return handler.template(request.query_params.get("lang") == "en")
        return blank_table(
            "opening-" + handler.KIND,
            request.query_params.get("lang") == "en",
            handler.COLUMNS,
            handler.REQUIRED,
        )

    @action(detail=True, methods=["get"])
    def source(self, request, pk=None):
        item = self.get_object()
        return FileResponse(
            io.BytesIO(intake.source(item)),
            as_attachment=True,
            filename=item.source_name,
            content_type="application/octet-stream",
        )

    def create(self, request):
        item = intake.submit(request, self.handler)
        return Response(self.get_serializer(item).data, status=201)

    def retrieve(self, request, pk=None):
        item = self.get_object()
        return Response(
            dict(
                **self.get_serializer(item).data,
                controls=item.controls,
                rows=item.rows,
                **self.records(item),
            )
        )

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        item = intake.decide(request, self.handler, self.get_object())
        return Response(self.get_serializer(item).data)


class Adjust(serializers.Serializer):
    line = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    charge_version = serializers.IntegerField(min_value=1)
    effective_on = serializers.DateField()
    reason = serializers.CharField(max_length=400)


class Balances(Batches):
    @action(detail=False, methods=["get"], url_path="for-shipment")
    @consistent_read
    def for_shipment(self, request):
        require(request, evidence.READERS)
        job = get_object_or_404(
            Shipment,
            workspace=request.workspace,
            pk=positive_id(request.query_params.get("shipment")),
        )
        page = positive_id(request.query_params.get("page", 1))
        return Response(evidence.prior(job, start=(page - 1) * evidence.PAGE))

    def records(self, item):
        adjustments = (
            OpeningReturn.objects.filter(
                workspace=self.request.workspace,
                line__batch=item,
                line__workspace=self.request.workspace,
            )
            .select_related("preparer__user", "reviewer__user", "line")
            .order_by("-pk")
        )
        return dict(
            links=posting.links(item),
            adjustments=[
                dict(
                    **summary(x, self.request),
                    line=x.line_id,
                    row=x.line.row,
                    reason=x.reason,
                    effective_on=x.effective_on,
                    digest=posting.confirmation(x),
                )
                for x in adjustments
            ],
        )

    @action(detail=True, methods=["post"], url_path="request-return")
    def request_return(self, request, pk=None):
        item = self.get_object()
        form = Adjust(data=request.data)
        form.is_valid(raise_exception=True)
        posting.request_return(request, item, form.validated_data)
        return Response(self.get_serializer(item).data)

    @action(detail=True, methods=["post"], url_path="decide-return")
    def decide_return(self, request, pk=None):
        item = self.get_object()
        posting.release_return(request, item, positive_id(request.data.get("adjustment")))
        return Response(self.get_serializer(item).data)


class ShipmentPreview(Preview):
    handler = jobs
    roles = OPERATIONS


class Shipments(Batches):
    handler = jobs
    write_roles = OPERATIONS
    read_roles = (*OPERATIONS, Role.AUDITOR)

    def records(self, item):
        return dict(links=jobs.links(item))

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        if request.data.get("action") != "withdraw":
            require(request, LEADS)
        return super().decide(request, pk)
