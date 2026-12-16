# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A client can see their originals and explicit outbound questions, never internal notes."""

from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

from django.db.models import Exists, OuterRef, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers as s
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from .. import correspondence
from ..access import Conflict, check_version, next_number, positive_id, record_event, revise
from ..application.clarify import REQUIRED, questions
from ..boards.freight import ensure
from ..documents import conflicts
from ..models import Enquiry
from ..records import text_input
from . import prices, quotes
from .access import ClientEndpoint
from .destinations import named
from .models import ClientAccess, ClientQuestion
from .pages import page, read

FINAL = ("archived", "won")


def guide(fields, issues=()):
    missing = [k for k in (*REQUIRED, "weight", "volume") if not fields.get(k) or k in issues]
    return questions(dict(block="missing", missing=missing, facts=fields))


def for_staff(item):
    if not item.portal_id:
        return None
    return dict(
        contact=item.portal.contact,
        customer=item.customer.name,
        number=item.portal.number,
        price=item.client_price.presentation["rate"] if item.client_price_id else "",
        suggestion=guide(item.fields, conflicts(item)),
        questions=list(item.questions.values("message", "created_at", "answered_id")),
    )


def ask(req, item):
    ensure(item.portal_id and item.state not in FINAL, "当前委托不能继续向门户提问。")
    ensure(
        named(
            ClientAccess.objects.filter(workspace=req.workspace),
            req,
            item.customer,
            rights=("quotes",),
        )
        .filter(pk=item.portal_id)
        .exists(),
        "联系人授权已变更，请先核实。",
    )
    text = text_input(req, "message", 1500)
    ensure(not item.questions.filter(message=text, answered=None).exists(), "已提交此问题。")
    question = item.questions.create(workspace=req.workspace, author=req.member, message=text)
    revise(item)
    record_event(req, item, "ask_customer", question=question.pk, access=item.portal_id)


def packet(req):
    data, files = correspondence.packet(req)
    fields, candidates = correspondence.collect_fields(data["subject"], data["body"], files)
    selected = None
    if ident := req.data.get("price"):
        selected = get_object_or_404(prices.rows(req), pk=positive_id(ident))
        row = prices.item(selected)
        for k in ("mode", "direction", "origin", "destination", "category", "equipment"):
            fields.setdefault(k, row[k])
            candidates.setdefault(k, []).append(
                dict(value=row[k], source=row["rate"] + " V" + str(row["seq"]))
            )
    return data, files, fields, candidates, selected


def create(req):
    data, files, fields, candidates, price = packet(req)
    correspondence.available(req.workspace, data)
    item = Enquiry.objects.create(
        workspace=req.workspace,
        portal=req.portal,
        client_price=price,
        customer=req.customer,
        number=next_number(req.workspace, "E"),
        fields=fields,
        candidates=candidates,
        **data,
    )
    from ..rfq.routing import register

    register(item)
    correspondence.attach(req, item, files)
    record_event(
        req,
        item,
        "receive",
        attachments=len(files),
        checksum=item.source_hash,
        portal=req.portal.number,
        price=price.pk if price else None,
    )
    return item


def own(item, req):
    return item.attachments.filter(
        Q(reply=None) | Q(reply__portal=req.portal), workspace=req.workspace
    ).order_by("pk")


def summary(item):
    return dict(
        id=item.pk,
        version=item.version,
        number=item.number,
        subject=item.subject,
        created=item.created_at,
        status=item.state
        if item.state in FINAL
        else "action"
        if item.unanswered
        else "received"
        if item.state == "new"
        else "reviewed",
    )


def detail(item, req):
    files = own(item, req)
    entries = [
        dict(
            id=f.pk,
            name=f.filename,
            checksum=f.checksum,
            reply=f.reply_id,
            current=not f.replaced_by_id,
        )
        for f in files.defer("data", "text")
    ]
    return dict(
        **summary(item),
        offers=quotes.from_inquiry(req, item),
        body=item.body,
        price=item.client_price.presentation["rate"] if item.client_price_id else "",
        questions=[
            dict(id=m.pk, message=m.message, sent=m.created_at, answered=m.answered_id)
            for m in item.questions.all()
        ],
        replies=list(
            item.replies.filter(portal=req.portal)
            .order_by("-edition")
            .values("id", "subject", "body", "created_at")
        ),
        files=entries,
    )


def rows(req):
    pending = ClientQuestion.objects.filter(enquiry_id=OuterRef("pk"), answered=None)
    return (
        Enquiry.objects.filter(portal=req.portal, workspace=req.workspace, customer=req.customer)
        .annotate(unanswered=Exists(pending))
        .defer("original")
    )


class ExternalIntake(ClientEndpoint):
    scopes = ("quotes",)
    throttle_classes = [ScopedRateThrottle]

    def get_throttles(self):
        self.throttle_scope = "intake" if self.request.method == "POST" else None
        return super().get_throttles()


class Preview(ExternalIntake):
    readonly_post = True

    def post(self, request):
        _, _, fields, candidates, _ = packet(request)
        issues = conflicts(SimpleNamespace(candidates=candidates))
        return Response(
            dict(
                fields=fields,
                candidates=candidates,
                conflicts=issues,
                missing=[k for k in (*REQUIRED, "weight", "volume") if not fields.get(k)],
            )
        )


class Inquiries(ExternalIntake):
    def get(self, request, pk=None):
        q = rows(request)
        if pk is not None:
            return Response(detail(get_object_or_404(q, pk=positive_id(pk)), request))
        if search := read(request.query_params, "q"):
            q = q.filter(
                Q(subject__icontains=search)
                | Q(number__icontains=search)
                | Q(body__icontains=search)
            )
        return Response(
            page(
                request.query_params,
                q.order_by("-updated_at", "-pk"),
                summary,
                {
                    "action": Q(unanswered=True) & ~Q(state__in=FINAL),
                    "open": ~Q(state__in=FINAL),
                    "done": Q(state__in=FINAL),
                },
            )
        )

    def post(self, request, pk=None):
        if pk is None:
            item = create(request)
        else:
            item = get_object_or_404(rows(request), pk=positive_id(pk))
            check_version(request, item)
            ensure(not request.data.get("price"), "补件不可重新指定价表。")
            raw = (
                request.data.getlist("answers")
                if hasattr(request.data, "getlist")
                else request.data.get("answers", [])
            )
            answered = s.ListField(
                child=s.IntegerField(min_value=1, max_value=2**63 - 1), max_length=200
            ).run_validation(raw)
            ready = item.questions.filter(answered=None, pk__in=answered)
            ensure(ready.count() == len(answered), "请核对本次回复的问题。")
            reply = correspondence.amend(request, item)
            ready.update(answered=reply)
        return Response(
            dict(id=item.pk, number=item.number, version=item.version), status=200 if pk else 201
        )


class Original(ExternalIntake):
    def get(self, request, pk, file):
        item = get_object_or_404(rows(request), pk=positive_id(pk))
        upload = get_object_or_404(own(item, request), pk=positive_id(file))
        data = bytes(upload.data)
        if sha256(data).hexdigest() != upload.checksum:
            raise Conflict("文件校验失败，请联系货代。")
        return FileResponse(
            BytesIO(data),
            filename=upload.filename,
            as_attachment=True,
            content_type="application/octet-stream",
        )
