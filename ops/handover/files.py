# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A linked file is shared only for its exact reviewed delivery and revision."""

from io import BytesIO
from zoneinfo import ZoneInfo

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import (
    OPERATIONS,
    Conflict,
    Scoped,
    next_number,
    positive_id,
    record_event,
    require,
    revise,
)
from ..boards.freight import ensure
from ..dispatches import attachments
from ..dossiers import service
from ..dossiers.models import Dossier
from ..dossiers.packets import Packets
from ..extraction import extract
from ..files import read_file
from ..models import Document
from ..records import ensure_open
from ..report_read import consistent_read
from .authority import links, require_active
from .models import ExchangeFile
from .views import evidence


def approved(link, jobs):
    return (
        Dossier.objects.filter(
            workspace=link.workspace,
            shipment__in=jobs,
            recipient=link.recipient_agent.name,
            state="ready",
            direction="out",
            medium="electronic",
            purpose__in=["trade", "delivery", "custom"],
        )
        .select_related("shipment")
        .order_by("pk")
    )


def pack_info(link, p):
    agent = link.recipient_agent
    return attachments.batch(p, p.shipment, {"name": agent.name, "audience": "agent"})


def files(link, jobs, keys):
    packs = list(approved(link, jobs).filter(pk__in=keys))
    ensure(len(packs) == len(keys) and keys, "请选定为本代理复核的电子交单批次。")
    source = []
    payload = []
    seen = set()
    size = 0
    for p in packs:
        item = pack_info(link, p)
        item["job"] = p.shipment.number
        source.append(item)
        for f in item["files"]:
            ensure(f["document"] not in seen, "同一原件不能重复交付。")
            seen.add(f["document"])
            size += f["size"]
            payload.append(
                {
                    "job": p.shipment.number,
                    "slot": len(payload) + 1,
                    "pack": p.number,
                    "revision": p.revision,
                    **{k: f[k] for k in ("kind", "checksum", "mime", "size", "name")},
                }
            )
    ensure(
        size <= attachments.LIMIT and len(payload) <= 100,
        "一次交接文件总计不超过 16 MB 和 100 件。",
    )
    return source, payload


class Options(Scoped, APIView):
    @consistent_read
    def get(self, request):
        from .projection import load_source

        require(request, OPERATIONS)
        w = request.workspace
        q = request.query_params
        kind = serializers.ChoiceField(choices=("shipment", "consol")).run_validation(q.get("kind"))
        link = get_object_or_404(links(), workspace=w, pk=positive_id(q.get("link")))
        record, _, jobs = load_source(w, kind, positive_id(q.get("source")))
        require_active(link, record.mode, ["documents"])
        options = []
        for p in approved(link, jobs):
            try:
                batch = pack_info(link, p)
            except APIException:
                continue
            options.append(
                {
                    "id": p.pk,
                    "number": p.number,
                    "revision": p.revision,
                    "job": p.shipment.number,
                    "files": [{"name": f["name"], "size": f["size"]} for f in batch["files"]],
                }
            )
        return Response(options)


def deliver(req, x):
    if not x.basis.get("packs"):
        return
    houses = {h.source.number: h for h in x.houses.select_related("source")}
    slot = 0
    for batch in x.basis["packs"]:
        house = houses[batch["job"]]
        p = get_object_or_404(approved(x.link, [house.source]), pk=batch["id"])
        issue = p.history.get(pk=batch["issue"])
        items = {i.document_id: i for i in p.items.filter(pk__in=issue.snapshot["included"])}
        for f in batch["files"]:
            attachments.read_file(house.source, f)
            slot += 1
            ExchangeFile.objects.create(
                transfer=x, slot=slot, house=house, issue=issue, item=items[f["document"]]
            )
        Packets(req).send(p, {"at": x.released, "tracking": x.number, "evidence": x.digest})
        record_event(
            req, p, "send", source=x.number, revision=batch["revision"], reference=x.digest
        )


def entry(x, slot):
    return get_object_or_404(
        x.files.select_related(
            "house__source", "house__arrival", "issue__dossier", "item__document"
        ),
        slot=positive_id(slot),
    )


def read_checked(x, f):
    item = f.item
    issue = f.issue
    p = issue.dossier
    if not (
        p.workspace_id == x.workspace_id
        and p.shipment_id == f.house.source_id
        and p.recipient == x.link.recipient_agent.name
        and p.state in ("sent", "complete")
        and issue.state in ("sent", "complete")
        and issue.tracking == x.number
        and issue.revision == p.revision
        and issue.pk == p.history.first().pk
        and item.dossier_id == p.pk
        and item.state in ("sent", "accepted")
        and item.pk in issue.snapshot["included"]
    ):
        raise Conflict("文件交付已撤销、退回或变更，请联系发件方。")
    service.check(p, timezone.localdate(timezone=ZoneInfo(x.workspace.time_zone)), issue)
    data = x.payload["documents"][f.slot - 1]
    original = next((v for v in issue.snapshot["contents"]["items"] if v["item"] == item.pk), None)
    if (
        not original
        or original["document"] != item.document_id
        or original["checksum"] != data["checksum"]
    ):
        raise Conflict("原件与交单依据不符。")
    raw = attachments.read_file(
        f.house.source, {**data, "document": item.document_id, "version": original["version"]}
    )
    return raw, data


def check(x):
    from .projection import digest

    require_active(x.link, x.mode, ["documents"])
    if (
        not x.current
        or x.state not in ("sent", "accepted")
        or "documents" not in x.payload["fields"]
        or digest(x) != x.digest
    ):
        raise Conflict("请按最新有效交接查阅文件。")


class Download(Scoped, APIView):
    @consistent_read
    def get(self, request, pk, slot):
        from .mailbox import visible

        require(request, OPERATIONS)
        x = get_object_or_404(visible(request.workspace), pk=positive_id(pk))
        if x.state == "draft" and x.workspace_id == request.workspace.pk:
            from .projection import digest

            require_active(x.link, x.mode, ["documents"])
            index = positive_id(slot) - 1
            entries = [(p, f) for p in x.basis.get("packs", []) for f in p["files"]]
            if digest(x) != x.digest or index >= len(entries):
                raise Conflict("请核对交接草稿。")
            pack, data = entries[index]
            p = get_object_or_404(Dossier, pk=pack["id"], workspace=request.workspace)
            if pack_info(x.link, p) != {k: v for k, v in pack.items() if k != "job"}:
                raise Conflict("交单版本已变化，请重新制单。")
            raw = attachments.read_file(p.shipment, data)
        else:
            check(x)
            f = entry(x, slot)
            if f.result == "returned":
                raise Conflict("该文件已退补。")
            raw, data = read_checked(x, f)
        response = FileResponse(
            BytesIO(raw),
            filename=data["name"],
            as_attachment=True,
            content_type="application/octet-stream",
        )
        response["Cache-Control"] = "private, no-store"
        return response


def take(req, x, f, proof):
    check(x)
    if (
        x.state != "accepted"
        or f.decided
        or not pending_file(x, f)
        or not f.house.arrival_id
        or f.house.arrival.workspace_id != req.workspace.pk
    ):
        raise Conflict("请先接收本版本，并确认文件尚未处理。")
    result = serializers.ChoiceField(choices=["accepted", "returned"]).run_validation(
        req.data.get("result")
    )
    j = f.house.arrival
    ensure_open(j)
    if result == "accepted":
        raw, data = read_checked(x, f)
        kind = f.item.document.kind
        ensure(
            not j.documents.filter(
                kind=kind, checksum=data["checksum"], archived_reason=""
            ).exists(),
            "本票已有相同文件，请核对并退补重复项。",
        )
        parsed = read_file(data["name"], raw)
        f.document = Document.objects.create(
            workspace=req.workspace,
            shipment=j,
            number=next_number(req.workspace, "D"),
            kind=kind,
            **parsed,
            fields=extract(parsed["text"]),
        )
        record_event(
            req,
            f.document,
            "upload",
            filename=data["name"],
            shipment=j.number,
            checksum=data["checksum"],
            transfer=x.number,
            slot=f.slot,
        )
        record_event(req, j, "document", document=f.document.number, kind=kind)
    f.result = result
    f.decided = timezone.now()
    f.receipt = next_number(req.workspace, "DR")
    f.save(update_fields=["result", "document", "decided", "receipt"])
    record_event(
        req,
        x,
        "office_file_received",
        x.receipt,
        slot=f.slot,
        result=result,
        receipt=f.receipt,
        evidence=proof,
    )


def pending_file(x, f):
    p = f.issue.dossier
    return (
        p.workspace_id == x.workspace_id
        and f.issue.tracking == x.number
        and f.item.dossier_id == p.pk
        and p.revision == f.issue.revision
        and p.state == f.issue.state == f.item.state == "sent"
    )


def post(req, x, f, proof):
    p = f.issue.dossier
    if not (
        f.decided
        and not f.posted
        and p.workspace_id == req.workspace.pk
        and pending_file(x, f)
        and p.history.first().pk == f.issue_id
    ):
        raise Conflict("请核对原交单版本和未登记的逐件回执。")
    Packets(req).receive(
        p,
        dict(
            at=f.decided,
            items=[dict(item=str(f.item_id), state=f.result, receipt=f.receipt + " · " + x.number)],
        ),
    )
    f.posted = timezone.now()
    f.save(update_fields=["posted"])
    record_event(
        req,
        p,
        "receive",
        source=x.number,
        receipt=f.receipt,
        result=f.result,
        slot=f.slot,
        evidence=proof,
    )


class Decision(Scoped, APIView):
    write_roles = OPERATIONS

    def post(self, request, pk, slot, decision):
        from .mailbox import detail, locked

        ensure(decision in ("take", "post"), "请选择收件处理或登记回执。")
        x = locked(request, pk, incoming=decision == "take")
        f = entry(x, slot)
        proof = evidence(request)
        if decision == "take":
            take(request, x, f, proof)
        else:
            post(request, x, f, proof)
        revise(x)
        return Response(detail(request, x, True))


def replies(x, out):
    return [
        {
            "slot": f.slot,
            "result": f.result,
            "decided": f.decided,
            "receipt": f.receipt,
            "posted": f.posted,
            "pending": pending_file(x, f)
            and (
                out
                or f.house.arrival_id is not None
                and f.house.arrival.stage not in ("cancelled", "closed", "undelivered")
            ),
            "available": (
                f.item.state in ("accepted", "sent")
                and f.issue.state in ("sent", "complete")
                and f.issue.dossier.state in ("sent", "complete")
                and f.issue.dossier.revision == f.issue.revision
            ),
            **({"pack": f.issue.dossier_id} if out else {"document": f.document_id}),
        }
        for f in x.files.select_related("issue__dossier", "item", "house__arrival").order_by("slot")
    ]
