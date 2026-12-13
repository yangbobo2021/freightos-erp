# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
import zipfile

from django.db.models import Q
from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import resolve_action
from ..boards.freight import amount_text as num
from ..boards.freight import ensure
from ..controls.service import guard as screen
from ..models import Stage
from ..movement import Direction, reached
from ..road import proofs
from ..transit.process import guard as transit
from . import common as c
from . import movements, orders, variances
from .models import RiverMovement, RiverReceiptLot, RiverSignoff


def release(r, at):
    if not r.shipment_id:
        return
    job = r.shipment
    final = (
        not r.leg_id or not job.legs.filter(sequence__gt=r.leg.sequence, void_reason="").exists()
    )
    if final:
        required = {
            Direction.IMPORT: Stage.CLEARED,
            Direction.TRANSIT: Stage.RELEASED,
            Direction.CROSS: Stage.RELEASED,
        }.get(job.direction, Stage.ARRIVED)
        ensure(reached(job, required), "请先核实单票到达与适用放行。")
        transit(job, "release", at)
        ensure(
            not job.milestones.filter(occurred_on__gt=timezone.localdate(at)).exists(),
            "提货早于单票节点。",
        )
    else:
        ensure(r.leg.arrived_at and r.leg.arrived_at <= at, "内河段仍有未交接委托。")
    screen(job, day=timezone.localdate(at))


def accept(board, r, d):
    last = (
        RiverMovement.objects.filter(load__lot__order=r, load__active=True, kind="unload")
        .order_by("-at")
        .first()
    )
    ensure(last, "尚无卸货实绩。")
    c.actual(d["at"], last.at)
    release(r, d["at"])
    attachments = proofs.capture(d)
    same = Q()
    for key in ("photo_hash", "signed_hash"):
        if attachments[key]:
            same |= Q(**{key: attachments[key]})
    if same:
        ensure(
            not RiverSignoff.objects.filter(same, workspace=board.ws).exists(),
            "已有相同签名或影像，请核实。",
        )
    items = d["lines"]
    c.picked(items, "lot")
    for v in items:
        lot = v["lot"]
        ensure(
            not hasattr(lot, "receipt_line") and not lot.reason and lot.order_id == r.pk,
            "货批已签收或已变更。",
        )
        ensure(
            (v["packages"], v["weight"], v["seal"]) == movements.measured(lot),
            "请核对签收件重及封志。",
        )
    doc = board.add(
        RiverSignoff,
        "IWR",
        order=r,
        actor=board.req.member,
        **{key: d[key] for key in (*movements.META, "place", "authority")},
        **attachments,
    )
    for v in items:
        board.add(RiverReceiptLot, receipt=doc, **v)
    record_event(
        board.req,
        doc,
        "signoff",
        order=r.number,
        reference=doc.reference,
        lots=[x["lot"].mark for x in items],
    )
    if not orders.current(r).filter(receipt_line__isnull=True).exists():
        revise(r, state="done")
        resolve_action(board.req, route(c.ORDERS, r.pk), "river-receipt", d["evidence"])


def valid(orders_, job_day):
    for r in orders_:
        docs = list(r.receipts.all())
        ensure(
            docs and not orders.current(r).filter(receipt_line__isnull=True).exists(),
            "请核实内河签收记录。",
        )
        for doc in docs:
            ensure(not job_day or timezone.localdate(doc.at) <= job_day, "单票签收早于内河交接。")
            proofs.verify(doc)


def bundle(r):
    out = io.BytesIO()
    files = {}
    for doc in (
        r.receipts.select_related("actor__user").prefetch_related("lines__lot").order_by("pk")
    ):
        proofs.verify(doc)
        data = dict(
            format="portfold/river-receipt/1",
            number=doc.number,
            order=r.number,
            booking=r.booking,
            at=doc.at.isoformat(),
            recorded=doc.created_at.isoformat(),
            actor=doc.actor.user.username,
            authorised=doc.authorised,
            signature_sha256=doc.signed_hash,
            photo_sha256=doc.photo_hash,
            **{
                k: getattr(doc, k)
                for k in ("counterparty", "place", "authority", "reference", "evidence")
            },
            lots=[
                dict(
                    mark=x.lot.mark,
                    box=x.lot.code,
                    packages=x.packages,
                    gross=num(x.weight),
                    seal=x.seal,
                    discrepancies=variances.receipt(x.lot),
                )
                for x in doc.lines.all()
            ],
        )
        key = doc.number + "/"
        files[key + "record.json"] = json.dumps(
            data, sort_keys=True, indent=2, ensure_ascii=False
        ).encode()
        if doc.signature:
            files[key + "signature.png"] = bytes(doc.signature)
        if doc.photo:
            files[key + ("photo.jpg" if doc.mime == "image/jpeg" else "photo.png")] = bytes(
                doc.photo
            )
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, blob in files.items():
            archive.writestr(path, blob)
        archive.writestr(
            "SHA256SUMS",
            "".join(proofs.digest(blob) + "  " + path + "\n" for path, blob in files.items()),
        )
    return out.getvalue(), "application/zip"
