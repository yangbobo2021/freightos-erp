# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Inward document handoffs. Only staff acceptance can create a job document."""

from hashlib import sha256
from io import BytesIO

from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from ..access import Conflict, check_version, next_number, positive_id, record_event, revise
from ..boards.base import route
from ..boards.duties import live, request_action, resolve_action
from ..boards.freight import ensure
from ..extraction import extract
from ..files import limited, read_file
from ..models import Document, Stage
from ..records import ensure_open
from .access import ClientEndpoint, permitted
from .models import PaperRequest
from .pages import page, read
from .tracking import published

SLUG = "client-papers"
DUTY = "client-papers"
PENDING = ("requested", "change", "received")
KINDS = {
    "invoice": "商业发票|Commercial invoice",
    "packing": "装箱单|Packing list",
    "si": "补料单|Shipping instructions",
    "booking": "订舱确认|Booking",
    "hbl": "分单|House bill",
    "mbl": "直单|Direct bill",
    "pod": "签收证明|Proof of delivery",
    "other": "其他|Other",
}
STATES = {
    "requested": "等客户交件|Requested",
    "received": "待核收|In review",
    "change": "待补正|Correction needed",
    "accepted": "已核收|Taken into file",
    "void": "已终止|Discontinued",
}


def guard(job, target):
    if target in (Stage.CANCELLED, Stage.CLOSED):
        ensure(not job.client_papers.filter(state__in=PENDING).exists(), "请先核对或终止客户补件。")


def protect(job, attrs):
    if "customer" in attrs and job.customer_id != attrs["customer"].pk:
        ensure(not job.client_papers.exists(), "本票已发生客户补件，不能改换委托方。")


def follow(req, r):
    from .desk import RIGHTS

    link = route(SLUG, r.pk)
    prior = live(req, link, DUTY).select_related("owner__user").first()
    owner = prior.owner if prior else r.owner
    if owner and (
        owner.workspace_id != r.workspace_id
        or owner.role not in RIGHTS
        or not owner.active
        or not owner.user.is_active
    ):
        owner = None
    resolve_action(req, link, DUTY, "已更新 · " + r.number)
    if r.case_id:
        from ..care.papers import transition

        transition(req, r, owner)
    if r.state in PENDING:
        due = min(r.due, r.case.due_on) if r.case_id else r.due
        verb = "核收客户文件" if r.state == "received" else "跟进客户补件"
        request_action(
            req,
            link,
            DUTY,
            verb + " · " + r.number,
            KINDS[r.kind].split("|")[0] + " · " + r.shipment.number,
            shipment=r.shipment,
            owner=owner,
            due=due,
            urgent=due <= timezone.localdate(),
        )


def distinct(job, access, kind):
    ensure_open(job)
    ensure(job.direct or kind != "mbl", "请按分单交件。")
    ensure(
        not job.client_papers.filter(access=access, kind=kind, state__in=PENDING).exists(),
        "此类型已有未完成交接，请打开相关请求。",
    )


def checked(issue):
    raw = bytes(issue.data)
    if len(raw) != issue.size or sha256(raw).hexdigest() != issue.checksum:
        raise Conflict("原件核对失败，请重新提交。")
    return raw


def intake(req, r):
    ensure(r.state in ("requested", "change"), "此补件已处理，请刷新。")
    ensure_open(r.shipment)
    ensure(len(req.FILES.getlist("file")) == 1, "每次请提交一份文件。")
    upload = req.FILES["file"]
    note = s.CharField(max_length=300, allow_blank=True).run_validation(req.data.get("note", ""))
    ensure(len(upload.name) <= 200, "请把文件名缩短至 200 个字符以内。")
    raw = limited(upload)
    file = read_file(upload.name, raw)
    ensure(not r.issues.filter(checksum=file["checksum"]).exists(), "请提交补正后的新版本。")
    ensure(
        not r.shipment.client_papers.filter(
            access=req.portal,
            kind=r.kind,
            state="accepted",
            issues__checksum=file["checksum"],
            issues__document__archived_reason="",
        ).exists(),
        "已核收相同原件。",
    )
    rev = r.revision + 1
    issue = r.issues.create(workspace=req.workspace, revision=rev, note=note, size=len(raw), **file)
    revise(r, state="received", revision=rev)
    record_event(
        req, r, "client_upload", revision=rev, checksum=issue.checksum, access=req.portal.pk
    )
    follow(req, r)


def decide(req, r, decision, message):
    ensure_open(r.shipment)
    issue = r.issues.get(revision=r.revision)
    ensure(r.state == "received" and not issue.decision, "请先核对最新交件。")
    doc = None
    if decision == "accept":
        raw = checked(issue)
        ensure(
            not r.shipment.documents.filter(
                kind=r.kind, checksum=issue.checksum, archived_reason=""
            ).exists(),
            "已存在相同原件，请核实并终止重复交接。",
        )
        file = read_file(issue.filename, raw)
        doc = Document.objects.create(
            **file,
            shipment=r.shipment,
            workspace=req.workspace,
            kind=r.kind,
            number=next_number(req.workspace, "D"),
            fields=extract(file["text"]),
        )
        record_event(
            req,
            doc,
            "upload",
            filename=doc.filename,
            shipment=r.shipment.number,
            checksum=doc.checksum,
            access=r.access_id,
            source=r.number,
            revision=r.revision,
        )
        record_event(req, r.shipment, "document", document=doc.number, kind=r.kind)
    revise(
        issue,
        document=doc,
        decision=decision,
        decided_by=req.member,
        decided_at=timezone.now(),
        reply=message,
    )
    revise(r, state="accepted" if doc else "change")
    follow(req, r)


def summary(r):
    return dict(
        id=r.pk,
        version=r.version,
        number=r.number,
        kind=r.kind,
        state=r.state,
        due=r.due,
        shipment=r.shipment_id,
        job=r.shipment.number,
        reference=r.shipment.reference,
        revision=r.revision,
    )


def detail(req, r):
    case = None
    if r.case_id and permitted(req, "service"):
        from .services import rows

        case = rows(req).filter(pk=r.case_id, shipment=r.shipment).values("id", "number").first()
    return dict(
        **summary(r),
        case=case,
        message=r.message,
        closure=r.closure,
        closed_at=r.closed_at,
        issues=list(
            r.issues.values(
                "revision",
                "created_at",
                "filename",
                "size",
                "checksum",
                "note",
                "decision",
                "reply",
                "decided_at",
            )
        ),
    )


class Papers(ClientEndpoint):
    scopes = ("track", "documents")
    throttle_classes = [ScopedRateThrottle]

    def get_throttles(self):
        self.throttle_scope = "intake" if self.request.method == "POST" else None
        return super().get_throttles()

    def rows(self, req):
        return PaperRequest.objects.filter(
            workspace=req.workspace, access=req.portal, shipment__in=published(req)
        ).select_related("shipment")

    def get(self, request, pk=None, revision=None):
        rows = self.rows(request)
        if pk is not None:
            r = get_object_or_404(rows, pk=positive_id(pk))
            if revision is not None:
                issue = get_object_or_404(
                    r.issues.filter(workspace=request.workspace), revision=positive_id(revision)
                )
                return FileResponse(
                    BytesIO(checked(issue)),
                    filename=issue.filename,
                    as_attachment=True,
                    content_type="application/octet-stream",
                )
            return Response(detail(request, r))
        params = request.query_params
        if target := params.get("job"):
            rows = rows.filter(shipment_id=positive_id(target))
        if term := read(params, "q"):
            rows = rows.filter(
                Q(number__icontains=term)
                | Q(shipment__number__icontains=term)
                | Q(shipment__reference__icontains=term)
            )
        return Response(
            page(
                params,
                rows.order_by("-updated_at", "-pk"),
                summary,
                {
                    "action": Q(state__in=("requested", "change")),
                    "office": Q(state="received"),
                    "done": ~Q(state__in=PENDING),
                },
            )
        )

    def post(self, request, pk=None, revision=None):
        ensure(not revision and request.FILES, "请选择要交接的文件。")
        if pk is None:
            shipment = get_object_or_404(
                published(request), pk=positive_id(request.data.get("shipment"))
            )
            check_version(request, shipment)
            kind = s.ChoiceField(choices=KINDS).run_validation(request.data.get("kind"))
            distinct(shipment, request.portal, kind)
            from .desk import RIGHTS

            r = PaperRequest.objects.create(
                workspace=request.workspace,
                number=next_number(request.workspace, "CP"),
                owner=shipment.owner
                if shipment.owner_id and shipment.owner.role in RIGHTS
                else None,
                access=request.portal,
                kind=kind,
                shipment=shipment,
                due=timezone.localdate(),
            )
        else:
            r = get_object_or_404(self.rows(request), pk=positive_id(pk))
            check_version(request, r)
        intake(request, r)
        return Response(dict(id=r.pk, version=r.version), status=200 if pk else 201)
