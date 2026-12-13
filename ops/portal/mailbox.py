# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Delivery is to a single named grant and version, never an account-wide file share."""

from io import BytesIO

from django.db.models import F, Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import APIException, NotFound
from rest_framework.response import Response

from ..access import Conflict, check_version, positive_id, record_event
from ..boards.freight import ensure
from ..dispatches.attachments import read_file
from ..dispatches.models import DispatchEdition
from ..dispatches.service import checksum, receive
from ..dossiers.packets import Packets
from ..dossiers.service import check
from .access import ClientEndpoint, permitted, require
from .pages import page, read
from .tracking import published


def editions(req):
    q = DispatchEdition.objects.filter(
        workspace=req.workspace,
        portal=req.portal,
        channel="portal",
        hidden_at=None,
        sent_at__isnull=False,
        notice__workspace=req.workspace,
        notice__audience="customer",
        notice__shipment__in=published(req),
        notice__recipient=req.customer,
        notice__revision=F("revision"),
        notice__state__in=("sent", "confirmed", "complete", "change"),
    )
    if not permitted(req, "documents"):
        q = q.filter(pack=None)
    return q.select_related("notice__shipment", "pack__shipment").order_by("-sent_at", "-pk")


def clean(v):
    if checksum(v.basis, v.subject, v.text) != v.digest:
        raise Conflict("已发版本无法校验，请向货代核实。")
    return v


def summary(v):
    clean(v)
    j = v.notice.shipment
    return dict(
        id=v.pk,
        version=v.version,
        number=v.notice.number,
        revision=v.revision,
        shipment=j.pk,
        job=j.number,
        reference=j.reference,
        subject=v.subject,
        sent=v.sent_at,
        outcome=v.outcome,
        required=v.response_required,
        due=v.due,
        files=len((v.basis["pack"] or {}).get("files", [])),
        pending=bool(v.pack_id and v.pack.state == "sent"),
    )


def manifest(v):
    p = v.pack
    meta = v.basis["pack"]
    if (
        not p
        or not meta
        or p.state not in ("sent", "complete")
        or p.pk != meta["id"]
        or p.revision != meta["revision"]
        or p.shipment_id != v.notice.shipment_id
        or p.workspace_id != v.workspace_id
        or hasattr(p, "broker_bundle")
    ):
        return {}
    h = p.history.first()
    if not h or h.pk != meta["issue"] or h.tracking != v.reference or h.state != p.state:
        return {}
    try:
        check(p, timezone.localdate(), h)
    except APIException:
        return {}
    included = set(h.snapshot["included"])
    rows = {
        r.document_id: r
        for r in p.items.filter(pk__in=included, state__in=("sent", "accepted", "returned"))
    }
    if len(rows) != len(meta["files"]) or set(rows) != {f["document"] for f in meta["files"]}:
        return {}
    return {i: (f, rows[f["document"]]) for i, f in enumerate(meta["files"], 1)}


def detail(v):
    fields = summary(v)
    files = manifest(v)
    return dict(
        **fields,
        text=v.text,
        reply_at=v.outcome_at,
        digest=v.digest,
        pack_version=v.pack.version if files else None,
        attachments=[
            dict(
                index=i,
                name=f["name"],
                size=f["size"],
                checksum=f["checksum"],
                result=x.state,
                at=x.received_at,
            )
            for i, (f, x) in files.items()
        ],
    )


def selected(v, index):
    pair = manifest(v).get(positive_id(index))
    if not pair:
        raise NotFound("请核实交单版本。")
    return pair


class Mailbox(ClientEndpoint):
    scopes = ("track",)

    def get(self, request, pk=None):
        q = editions(request)
        if pk is not None:
            return Response(detail(get_object_or_404(q, pk=positive_id(pk))))
        params = request.query_params
        if value := params.get("job"):
            q = q.filter(notice__shipment_id=positive_id(value))
        if term := read(params, "q"):
            q = q.filter(
                Q(notice__shipment__number__icontains=term)
                | Q(notice__number__icontains=term)
                | Q(subject__icontains=term)
                | Q(notice__shipment__reference__icontains=term)
            )
        return Response(
            page(
                params,
                q,
                summary,
                {
                    "reply": Q(response_required=True, outcome=""),
                    "files": Q(pack__state="sent"),
                    "answered": ~Q(outcome=""),
                },
            )
        )

    def post(self, request, pk=None):
        if pk is None:
            raise NotFound()
        v = clean(get_object_or_404(editions(request), pk=positive_id(pk)))
        check_version(request, v)
        data = request.data
        note = s.CharField(max_length=300).run_validation(data.get("note"))
        kind = s.ChoiceField(choices=["confirm", "amend", "accepted", "returned"]).run_validation(
            data.get("action")
        )
        at = timezone.now()
        if kind in ("confirm", "amend"):
            receive(request, v.notice, v, kind, at, note)
        else:
            require(request, "documents")
            f, x = selected(v, data.get("index"))
            if positive_id(data.get("pack_version")) != v.pack.version:
                raise Conflict("清单已更新，请核实最新回执。")
            ensure(x.state == "sent" and v.pack.state == "sent", "该文件已有回执。")
            if kind == "accepted":
                read_file(v.notice.shipment, f)
            Packets(request).receive(
                v.pack, dict(at=at, items=[dict(item=str(x.pk), state=kind, receipt=note)])
            )
            record_event(
                request,
                v.pack,
                "portal_receipt",
                revision=v.pack.revision,
                item=x.pk,
                digest=f["checksum"],
                visitor=request.portal.pk,
                outcome=kind,
            )
        return Response(dict(id=v.pk, result=kind))


class Download(ClientEndpoint):
    scopes = ("track", "documents")

    def get(self, request, pk, index):
        v = clean(get_object_or_404(editions(request), pk=positive_id(pk)))
        f, _ = selected(v, index)
        data = read_file(v.notice.shipment, f)
        return FileResponse(
            BytesIO(data),
            filename=f["name"],
            as_attachment=True,
            content_type="application/octet-stream",
        )
