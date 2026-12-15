# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Preserve the actual source bytes. Keep internal carrier text off customer-facing tasks."""

import hashlib
import json
import re
import unicodedata
from pathlib import Path

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import OPERATIONS, Conflict, next_number, record_event, require
from ..air.common import PLANNING
from ..files import MAX_TEXT, limited, parse_email, read_file
from ..models import Role
from .models import CarrierNotice


class Input(serializers.Serializer):
    mode = serializers.ChoiceField(choices=("air", "ocean", "pod"))
    subject = serializers.CharField(max_length=250, allow_blank=True, default="")
    sender = serializers.EmailField(max_length=254, allow_blank=True, default="")
    body = serializers.CharField(max_length=MAX_TEXT, allow_blank=True, default="")
    due_on = serializers.DateField(default=timezone.localdate)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def roles(mode):
    return PLANNING if mode in ("air", "pod") else OPERATIONS


def visible(req):
    require(req, PLANNING)
    query = CarrierNotice.objects.filter(workspace=req.workspace)
    if req.member.role == Role.DISPATCH:
        query = query.filter(mode__in=("air", "pod"))
    return query


def ensure_source(item):
    if digest(bytes(item.data)) != item.checksum:
        raise Conflict("承运通知原件校验失败，请联系主管核实。")


def part(kind, text, name="", checksum=""):
    return dict(kind=kind, name=name, text=text.replace("\0", "").strip(), checksum=checksum)


def clean(text):
    return "\n".join(
        " ".join(row.split())
        for row in unicodedata.normalize("NFKC", text).splitlines()
        if row.strip()
    )


def collect(req, d):
    files = req.FILES.getlist("file")
    if set(req.FILES) - {"file"} or len(files) > 1 or (not files and not d["body"]):
        raise ValidationError("请粘贴承运通知正文，或一次上传一份原件。")
    attachments = []
    subject, body, sender = d["subject"], d["body"], d["sender"]
    if files:
        upload = files[0]
        raw = limited(upload)
        name = re.sub(r"[\x00-\x1f]", "", Path(upload.name).name)[:200]
        if name.lower().endswith(".eml"):
            if subject or sender or body:
                raise ValidationError("EML 已含原文及附件，请单独提交。")
            mail, attachments = parse_email(raw)
            subject, body, sender = mail["subject"], mail["body"], mail["sender"][:254]
        else:
            attachments = [read_file(name, raw)]
    else:
        name = "notice.txt"
        raw = "\n".join(x for x in (sender, subject, body) if x).encode()
    sections = []
    if subject:
        sections.append(part("subject", subject))
    if body:
        sections.append(part("body", body))
    for file in attachments:
        text = file["text"]
        section = part("document" if text else "unread", text, file["filename"], file["checksum"])
        if len(text) >= MAX_TEXT:
            section["truncated"] = True
        sections.append(section)
    if sum(len(s["text"]) for s in sections) > MAX_TEXT:
        raise ValidationError("承运通知文字合计超过 6 万字，请分开核对。")
    title = subject or (attachments[0]["filename"] if attachments else body.splitlines()[0])
    normal = [clean(subject), clean(body), sorted(f["checksum"] for f in attachments)]
    fingerprint = digest(json.dumps(normal, ensure_ascii=False, separators=(",", ":")).encode())
    return dict(
        checksum=digest(raw),
        fingerprint=fingerprint,
        sections=sections,
        data=raw,
        filename=name,
        subject=title.replace("\0", "").strip()[:250],
        sender=sender.replace("\0", ""),
    )


def register(req):
    form = Input(data=req.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    require(req, roles(d["mode"]))
    source = collect(req, d)
    # Content equality only points at an earlier case. Never update an existing action.
    same = CarrierNotice.objects.filter(workspace=req.workspace).filter(
        Q(checksum=source["checksum"]) | Q(fingerprint=source["fingerprint"])
    )
    if same.exists():
        if prior := visible(req).filter(pk__in=same.values("pk")).first():
            return prior, False
        raise Conflict("该原件已登记，请联系主管核对所属业务。")
    item = CarrierNotice.objects.create(
        workspace=req.workspace,
        creator=req.member,
        owner=req.member,
        number=next_number(req.workspace, "CHG"),
        mode=d["mode"],
        due_on=d["due_on"],
        **source,
    )
    record_event(
        req, item, "receive", mode=item.mode, checksum=item.checksum, sections=len(item.sections)
    )
    return item, True


def pending(ctx):
    if ctx.role not in PLANNING:
        return
    notices = visible(ctx.req).filter(state="open").defer("sections", "data").order_by("pk")
    for item in notices.iterator():
        air = item.mode == "air"
        proof = item.mode == "pod"
        yield ctx.signal(
            item,
            "carrier-notice",
            "freight" if proof else "air" if air else "sea",
            "核对承运签收回单|Review proof of delivery"
            if proof
            else "核对航班通知|Check flight notice"
            if air
            else "核对船期通知|Check sailing notice",
            f"/carrier-notices/{item.pk}",
            (item.subject,) * 2,
            "逐项核实签收人、时间与实收件数。|Check the signer, delivery time and pieces received."
            if proof
            else "对照原件核对班次、日期和受影响的业务。|Check the service, timing and affected shipments against the original.",
            priority=1 if item.due_on <= ctx.today else 2,
            due=item.due_on,
            owner=item.owner_id,
            owner_roles=roles(item.mode),
            refs=[item.subject, item.sender, item.filename],
        )
