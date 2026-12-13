# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Packing lists and piece runs visible to the named shipper."""

from decimal import Decimal

from django.db.models import OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from ..access import Conflict, check_version, positive_id, record_event
from ..boards.freight import ensure
from ..files import limited
from ..loadsheet import manifest as m
from ..models import Stage
from ..records import text_input
from ..reportbook import export
from ..sales.presentation import checksum
from . import packing as p
from .access import ClientEndpoint
from .models import ClientLoad
from .pages import page, read
from .tracking import find, published


def query(req):
    return published(req).select_related("consol")


def selected(req, pk):
    job = get_object_or_404(query(req), pk=positive_id(pk))
    r = job.client_loads.filter(workspace=req.workspace, access=req.portal).first()
    return job, r


def summary(j):
    return dict(
        id=j.pk,
        version=j.version,
        number=j.number,
        reference=j.reference,
        stage=j.stage,
        origin=j.origin,
        destination=j.destination,
        mode=j.mode,
        direction=j.direction,
        state=j.packing or "",
        plan=j.plan or "",
    )


def detail(job, r):
    v = p.checked(r) if r else None
    return dict(
        id=job.pk,
        version=job.version,
        shipment=p.brief(job),
        stage=job.stage,
        editable=job.stage in (Stage.DRAFT, Stage.BOOKED)
        and (not r or r.state in ("draft", "change", "withdrawn", "void")),
        valid=p.active(r, v),
        differences=p.differences(job, v.manifest) if v else [],
        load_version=r.version if r else 0,
        number=r.number if r else "",
        state=r.state if r else "",
        revision=r.revision if r else 0,
        closing=r.closing_note if r else "",
        reopening=r.reopening if r else "",
        draft=m.inputs(r.draft["lines"]) if r and r.draft else [],
        draft_reference=r.draft.get("reference") if r else None,
        draft_note=r.draft.get("note") if r else None,
        current=v.manifest if v else None,
        digest=v.checksum if v else None,
        history=list(
            r.editions.values(
                "revision",
                "created_at",
                "checksum",
                "result",
                "answer",
                "processed",
                "revoked_at",
                "revoked_note",
            )
        )
        if r
        else [],
    )


def validate_request(req, job, r):
    check_version(req, job)
    if str(req.data.get("load_version")) != str(r.version if r else 0):
        raise Conflict("装箱资料已更新，请重新核实。")


def source(req, job):
    from ..imports import read_table

    p.ensure_available(job)
    files = req.FILES.getlist("file")
    ensure(len(files) == 1, "请提交一份 CSV 或 XLSX。")
    file = files[0]
    table = read_table(file.name, limited(file), m.COLUMNS, m.MANDATORY)
    return dict(lines=m.inputs(m.normalized(job, [row for _, row in table])))


def workbook(r, v):
    lines = v.manifest["lines"]
    info = v.approved["shipment"]
    ref = f"{r.number}-V{v.revision}"
    columns = [("first", 10), ("last", 10)] + [
        (k, 24 if k in ("goods", "marks") else 18) for k in m.COLUMNS
    ]

    def typed(row, k):
        value = row.get(k)
        if value is not None and k in ("weight", "volume", "net", "temp_min", "temp_max", *m.DIM):
            return Decimal(value)
        return value

    totals = v.manifest["totals"]
    return export(
        ref,
        [
            (
                "Packing list",
                ref + " · " + info["origin"] + " → " + info["destination"],
                columns,
                [[typed(row, k) for k, _ in columns] for row in lines],
            ),
            (
                "Handling units",
                v.manifest["reference"],
                [("unit", 18), ("packages", 18), ("gross_kg", 20), ("net_kg", 20), ("cbm", 20)],
                [
                    [
                        row.get("unit", "Total"),
                        row["packages"],
                        typed(row, "weight"),
                        typed(row, "net"),
                        typed(row, "volume"),
                    ]
                    for row in [*v.manifest["groups"], totals]
                ],
            ),
            (
                "Shipment",
                ref,
                [("field", 23), ("value", 72)],
                [
                    [k, val]
                    for k, val in {
                        **info,
                        "packing_ref": v.manifest["reference"],
                        "notes": v.manifest["note"],
                        "sha256": v.checksum,
                    }.items()
                ],
            ),
        ],
    )


def labels(req, r, job):
    ensure(r, "请先提交装箱单。")
    v = p.checked(r)
    if not p.active(r, v) or req.data.get("digest") != v.checksum:
        raise Conflict("尚未核收或资料已更新，请重新核对标签。")
    ensure(
        job.stage != Stage.DRAFT and (job.hbl or job.direct and job.consol_id and job.consol.mbl),
        "请先确认订舱和本票运单号。",
    )
    field = s.IntegerField(min_value=1, max_value=v.manifest["totals"]["packages"])
    start = field.run_validation(req.data.get("first"))
    end = field.run_validation(req.data.get("last"))
    ensure(start <= end < start + 200, "单次可生成 1 至 200 张标签。")
    record_event(
        req,
        r,
        "packing_labels",
        access=req.portal.pk,
        shipment=job.number,
        first=start,
        last=end,
        revision=r.revision,
        digest=v.checksum,
        identity=checksum(v.approved["shipment"]),
    )
    return dict(first=start, last=end, revision=v.revision, digest=v.checksum)


class Access(ClientEndpoint):
    scopes = ("track", "packing")


class Check(Access):
    readonly_post = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "intake"

    def post(self, request, pk):
        job, r = selected(request, pk)
        validate_request(request, job, r)
        return Response(source(request, job) if request.FILES else p.plan(request, job))


class Template(Access):
    def get(self, request):
        from ..imports import blank_table

        return blank_table(
            "packing", request.query_params.get("lang") == "en", m.COLUMNS, m.MANDATORY
        )


class Download(Access):
    def get(self, request, pk, revision):
        job, r = selected(request, pk)
        ensure(r, "请先确认版本。")
        v = p.checked(r)
        if not p.active(r, v) or v.revision != positive_id(revision):
            raise Conflict("请重新核对当前版本。")
        return workbook(r, v)


class Packing(Access):
    def get(self, request, pk=None, revision=None):
        if pk is not None:
            job, r = selected(request, pk)
            if revision is not None:
                ensure(r, "没有可查阅的装箱单。")
                v = get_object_or_404(r.editions, revision=positive_id(revision))
                if checksum(v.manifest) != v.checksum:
                    raise Conflict("装箱单校验失败。")
                return Response(dict(manifest=v.manifest, checksum=v.checksum, revision=v.revision))
            return Response(detail(job, r))
        child = ClientLoad.objects.filter(
            shipment_id=OuterRef("pk"), access=request.portal, workspace=request.workspace
        )
        rows = query(request).annotate(
            packing=Subquery(child.values("state")[:1]), plan=Subquery(child.values("number")[:1])
        )
        rows = rows.filter(Q(stage__in=(Stage.DRAFT, Stage.BOOKED)) | Q(packing__isnull=False))
        if term := read(request.query_params, "q"):
            rows = rows.filter(
                Q(pk__in=find(query(request), term).values("pk")) | Q(plan__icontains=term)
            )
        return Response(
            page(
                request.query_params,
                rows.order_by("-updated_at", "-pk"),
                summary,
                dict(
                    action=Q(packing__in=("draft", "change")),
                    waiting=Q(packing="submitted"),
                    confirmed=Q(packing="accepted"),
                ),
            )
        )

    def post(self, request, pk=None, revision=None):
        ensure(not revision and pk, "请按单票提交最新方案。")
        job, r = selected(request, pk)
        validate_request(request, job, r)
        action = s.ChoiceField(choices=("save", "submit", "withdraw", "labels")).run_validation(
            request.data.get("action")
        )
        if action == "labels":
            return Response(labels(request, r, job))
        if action == "withdraw":
            p.end(request, r, "withdrawn", text_input(request, "note"))
        else:
            r = p.save(request, job, r, action)
        return Response(dict(id=job.pk, number=r.number, load_version=r.version))
