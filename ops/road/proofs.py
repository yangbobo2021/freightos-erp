# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Capture only explicit handover evidence. Image content never confers authority."""

import base64
import hashlib
import io
import json
import zipfile

from django.db.models import Q
from PIL import Image, ImageOps
from rest_framework.exceptions import ValidationError

from ..access import revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.forms import Field, flag
from ..boards.freight import ensure
from .models import RoadReceipt

PROOFS = "road-receipts"
CAPTURE = [
    Field(
        "signature",
        "手写签名|Handwritten signature",
        "signature",
        limit=750_000,
        required=False,
        hint="经授权后请交由收货或交货人本人签写。|Have the authorised counterparty sign in person.",
    ),
    Field(
        "photo",
        "现场影像|Handover photo",
        "photo",
        limit=5_500_000,
        required=False,
        hint="只拍摄获准留存的交接凭据。上传前压缩至长边 1920 像素以内。|Capture authorised evidence only. The browser resizes to 1920 pixels or less.",
    ),
    flag(
        "authorised",
        "已获得签名及影像的采集和留存授权|Permission to capture and retain this evidence has been obtained",
    ),
]


def digest(data):
    return hashlib.sha256(bytes(data)).hexdigest() if data else ""


def decode(value, signature):
    if not value:
        return None, ""
    try:
        head, data = value.split(",", 1)
        allowed = {"data:image/png;base64": "PNG"}
        if not signature:
            allowed["data:image/jpeg;base64"] = "JPEG"
        fmt = allowed[head]
        blob = base64.b64decode(data, validate=True)
        with Image.open(io.BytesIO(blob), formats=[fmt]) as image:
            w, h = image.size
            ensure(
                32 <= w <= 4096
                and 20 <= h <= 4096
                and w * h <= (800_000 if signature else 8_000_000)
                and getattr(image, "n_frames", 1) == 1,
                "请使用有效尺寸的单张图片。",
            )
            image.verify()
        with Image.open(io.BytesIO(blob), formats=[fmt]) as image:
            rgba = image.convert("RGBA")
            white = Image.new("L", image.size, 255)
            white.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
            lo, hi = white.getextrema()
            ensure(hi - lo >= 20, "影像对比度不足，请重新采集。")
            if signature:
                black = white.point(lambda x: 255 if x < 185 else 0)
                bounds = black.getbbox()
                ensure(
                    bounds
                    and bounds[2] - bounds[0] >= 10
                    and bounds[3] - bounds[1] >= 5
                    and 20 <= black.histogram()[255] < w * h / 2,
                    "请由交接人确认签名完整。",
                )
        return blob, "image/png" if fmt == "PNG" else "image/jpeg"
    except ValidationError:
        raise
    except Exception as ex:
        raise ValidationError("无法核实图片，请重新采集。") from ex


def capture(d):
    ensure(d["authorised"] or not (d["photo"] or d["signature"]), "采集影像或签名须确认已获授权。")
    signed, _ = decode(d["signature"], True)
    photo, mime = decode(d["photo"], False)
    return dict(
        signature=signed,
        photo=photo,
        mime=mime,
        authorised=d["authorised"],
        signed_hash=digest(signed),
        photo_hash=digest(photo),
    )


def verify(r):
    ensure(
        digest(r.signature) == r.signed_hash and digest(r.photo) == r.photo_hash,
        "凭据摘要与内容不符，请先核实。",
    )


def thumb(value, signature):
    mode = "PNG" if signature else "JPEG"
    with Image.open(io.BytesIO(bytes(value))) as image:
        im = ImageOps.exif_transpose(image)
        im.thumbnail((900, 320) if signature else (960, 720))
        clean = Image.new("RGB", im.size, "white")
        if "A" in im.mode:
            clean.paste(im, mask=im.getchannel("A"))
        else:
            clean.paste(im.convert("RGB"))
        stream = io.BytesIO()
        clean.save(stream, mode, quality=88)
    return (
        "data:image/"
        + mode.lower()
        + ";base64,"
        + base64.b64encode(stream.getvalue()).decode("ascii")
    )


def metadata(r):
    e = r.event
    x = e.stop
    return dict(
        format="portfold/road-receipt/1",
        number=r.number,
        version=r.version,
        previous=r.previous.number if r.previous_id else "",
        status=r.state,
        review_needed=r.review_needed,
        run=e.run.number,
        site=x.place.code,
        order=x.order.number,
        customer_reference=x.order.reference,
        action=x.kind,
        quantity=e.pieces,
        goods=x.order.goods,
        at=e.at.isoformat(),
        recorded=e.created_at.isoformat(),
        receipt=r.reference,
        witness=r.witness,
        evidence=r.evidence,
        signature_sha256=r.signed_hash,
        photo_sha256=r.photo_hash,
        authorised=r.authorised,
        review=r.decision,
    )


def bundle(r):
    verify(r)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        files = {
            "record.json": json.dumps(
                metadata(r), sort_keys=True, indent=2, ensure_ascii=False
            ).encode()
        }
        if r.signature:
            files["signature.png"] = bytes(r.signature)
        if r.photo:
            files["photo.jpg" if r.mime == "image/jpeg" else "photo.png"] = bytes(r.photo)
        for name, blob in files.items():
            archive.writestr(name, blob)
        archive.writestr(
            "SHA256SUMS", "".join(digest(blob) + "  " + name + "\n" for name, blob in files.items())
        )
    return data.getvalue(), "application/zip"


def create(board, event, d, previous=None):
    files = capture(d)
    if previous:
        ensure(
            previous.state == "active" and not event.receipts.filter(state="draft").exists(),
            "已有待核实更正或凭据不是当前版本。",
        )
    ensure(
        not RoadReceipt.objects.filter(
            event__stop=event.stop, state="active", reference__iexact=d["reference"]
        )
        .exclude(event=event)
        .exists(),
        "本站已有该回执编号。",
    )
    check = Q()
    for k in ("signed_hash", "photo_hash"):
        if files[k]:
            check |= Q(**{k: files[k]})
    duplicated = (
        bool(check)
        and RoadReceipt.objects.filter(check, workspace=board.ws).exclude(event=event).exists()
    )
    x = board.add(
        RoadReceipt,
        "POD",
        event=event,
        author=board.req.member,
        state="draft" if previous else "active",
        previous=previous,
        evidence=d["evidence"],
        reference=d["reference"],
        witness=d["witness"],
        review_needed=duplicated,
        **files,
    )
    if previous:
        from .billing import proof_changed

        proof_changed(board, event.stop)
    if previous or duplicated:
        request_action(
            board.req,
            route(PROOFS, x.pk),
            "road-proof",
            x.number + " · 核实交接证据",
            shipment=event.stop.order.shipment,
        )
    return x


def check(board, r, d):
    reviewer = board.req.member
    ensure(
        reviewer.pk not in (r.author_id, r.event.actor_id), "须由未参与本次交接和更正的主管审核。"
    )
    verify(r)
    if r.previous_id:
        ensure(r.previous.state == "active" and r.previous.event_id == r.event_id, "原凭据已变化。")
    ok = d["decision"] == "accept"
    if r.state == "draft":
        if ok:
            ensure(
                not RoadReceipt.objects.filter(
                    event__stop=r.event.stop, state="active", reference__iexact=r.reference
                )
                .exclude(event=r.event)
                .exists(),
                "本站已有该回执编号。",
            )
            revise(r.previous, state="replaced")
            resolve_action(board.req, route(PROOFS, r.previous_id), "road-proof", "replaced")
        status = "active" if ok else "rejected"
    else:
        ensure(ok, "若无法确认，请发起凭据更正并保留原件。")
        status = r.state
    revise(r, reviewer=reviewer, state=status, decision=d["evidence"], review_needed=False)
    resolve_action(board.req, route(PROOFS, r.pk), "road-proof", status)
