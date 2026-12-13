# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Inbound originals, independent amendments and active source evidence."""

import csv
import hashlib
import io
import json
import re
from pathlib import Path

from django.db import models
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .access import Conflict, positive_id, record_event, revise
from .checks import normalize
from .extraction import observations, read_parts
from .files import MAX_BYTES, limited, parse_email, read_file
from .loadsheet.calculation import suggestions
from .loadsheet.reader import analyze
from .models import Attachment, Enquiry, EnquiryReply, Task
from .records import text_input


class Input(serializers.Serializer):
    subject = serializers.CharField(max_length=250)
    body = serializers.CharField(max_length=60000)
    sender = serializers.EmailField(max_length=254, allow_blank=True, default="")


def infer_kind(file):
    name = file["filename"].lower()
    if "packing" in name or "装箱" in name:
        return "packing"
    if "invoice" in name or "发票" in name:
        return "invoice"
    return "other"


def packet(request):
    uploads = request.FILES.getlist("file")
    if set(request.FILES) - {"file"}:
        raise ValidationError("请在文件栏上传原件。")
    if len(uploads) > 10 or sum(f.size for f in uploads) > MAX_BYTES:
        raise ValidationError("一次可附十份文件，合计不超过 8 MB。")
    raw = None
    name = ""
    payload = {k: request.data.get(k, "") for k in ("sender", "subject", "body")}
    if hasattr(request, "portal"):
        if any(file.name.lower().endswith(".eml") or len(file.name) > 200 for file in uploads):
            raise ValidationError("请提交业务文件，文件名最多 200 字符。")
        payload["sender"] = ""
    if any(file.name.lower().endswith(".eml") for file in uploads):
        if len(uploads) != 1 or any(payload.values()):
            raise ValidationError("EML 已含原文及附件，请单独提交。")
        upload = uploads[0]
        raw = limited(upload)
        payload, files = parse_email(raw)
        name = upload.name if len(upload.name) <= 200 else upload.name[:196] + ".eml"
        fingerprint = raw
    else:
        files = [read_file(file.name, limited(file)) for file in uploads]
        if request.data.get("file") and not files:
            raise ValidationError("请上传有效的原始文件。")
        if files:
            fingerprint = json.dumps(
                [
                    "documents",
                    [str(v).strip() for v in payload.values()],
                    sorted(f["checksum"] for f in files),
                ]
            ).encode()
            if not str(payload["subject"]).strip():
                payload["subject"] = files[0]["filename"]
            if not str(payload["body"]).strip():
                payload["body"] = payload["subject"]
        else:
            fingerprint = "\n".join(str(v).strip() for v in payload.values()).encode()
    if len(files) != len({file["checksum"] for file in files}):
        raise ValidationError("同批附件内容重复，请核对后上传。")
    for file in files:
        file.setdefault("kind", infer_kind(file))
        if file["filename"].casefold().endswith(".eml"):
            raise ValidationError("请单独上传原始邮件。")
    if hasattr(request, "portal"):
        identity = [
            "client",
            request.portal.pk,
            request.data.get("price") or "",
            hashlib.sha256(fingerprint).hexdigest(),
        ]
        fingerprint = json.dumps(identity).encode()
    checked = Input(data=payload)
    checked.is_valid(raise_exception=True)
    return {
        **checked.validated_data,
        "source_hash": hashlib.sha256(fingerprint).hexdigest(),
        "source_name": name,
        "original": raw,
    }, files


def source_lines(file):
    """Parse supported spreadsheet labels without interpreting formulas."""
    text = file["text"]
    extension = Path(file["filename"]).suffix.lower()
    if extension not in (".csv", ".xlsx"):
        return text
    try:
        reader = (
            csv.reader(io.StringIO(text), strict=True)
            if extension == ".csv"
            else (line.split("  ") for line in text.splitlines())
        )
        rows = [[value.strip() for value in row] for row in reader if any(row)]
    except csv.Error:
        return text
    if not rows:
        return text
    lines = ["  ".join(row) for row in rows[:700]]
    if (
        len(rows) == 2
        and len(rows[0]) == len(rows[1])
        and not any(re.match(r"[.\d]", v) for v in rows[0])
    ):
        lines = [f"{k}: {v}" for k, v in zip(rows[0], rows[1], strict=True)] + lines
    return "\n".join(lines)


def collect_fields(subject, body, attachments, *, edition=0):
    fields = {}
    candidates = {}

    def add(source, groups, checksum=None, grid=None, *, projection=False):
        for k, rows in groups.items():
            for row in rows:
                fields.setdefault(k, row["value"])
                opt = {"source": source, **row}
                if checksum:
                    opt["checksum"] = checksum
                if grid:
                    opt["loadsheet"] = grid["digest"]
                if projection and "line" in opt:
                    opt["preview_line"] = opt.pop("line")
                if edition:
                    opt["edition"] = edition
                candidates.setdefault(k, []).append(opt)

    title, message = read_parts([subject, body])
    add("subject", title)
    add("body", message)
    modes = {row["value"] for row in candidates.get("mode", [])}
    mode = next(iter(modes)) if len(modes) == 1 else ""
    names = [f["filename"] for f in attachments]
    for n, file in enumerate(attachments, 1):
        label = file["filename"]
        if names.count(label) > 1 or label in ("subject", "body", "mail", "previous"):
            label = f"#{n} · {label}"
        if grid := analyze(file):
            name = f"{label} · {grid['sheet']} · {grid['first']}–{grid['last']}"
            add(
                name,
                {key: [{"value": value}] for key, value in suggestions(grid).items()},
                file["checksum"],
                grid,
            )
        else:
            projected = source_lines(file)
            add(
                label,
                observations(projected, mode_hint=mode),
                file["checksum"],
                projection=projected != file["text"],
            )
    return fields, candidates


def attach(request, item, files, reply=None):
    for file in files:
        Attachment.objects.create(enquiry=item, workspace=request.workspace, reply=reply, **file)


def available(workspace, data, item=None):
    key = data["source_hash"]
    if Enquiry.objects.filter(workspace=workspace, source_hash=key).exists() or (
        EnquiryReply.objects.filter(workspace=workspace, source_hash=key).exists()
        if data["source_name"] or item is None
        else item.replies.filter(source_hash=key).exists()
    ):
        raise Conflict("这份来件已经收录，请核对原记录。")


def merge(item, reply, files, replaced):
    names = {f.filename for f in replaced}
    hashes = {f.checksum for f in replaced}
    recognized, candidates = collect_fields(reply.subject, reply.body, files, edition=reply.edition)

    def retained(option):
        if option["source"] == "previous":
            return False
        if "checksum" in option:
            return option["checksum"] not in hashes
        # Earlier imports identified their original attachments by name only.
        return option["source"] not in names

    for key, options in item.candidates.items():
        valid = [opt for opt in options if retained(opt)]
        if valid:
            candidates[key] = valid + candidates.get(key, [])
    for key, value in item.fields.items():
        entries = candidates.setdefault(key, [])
        if not any(normalize(key, v["value"]) == normalize(key, value) for v in entries):
            entries.insert(0, {"source": "previous", "value": value, "edition": item.edition})
    return {**recognized, **item.fields}, candidates


def amend(request, item):
    if item.state in ("archived", "won"):
        raise ValidationError("已归档或成交，请在当前业务处理后续资料。")
    visitor = getattr(request, "portal", None)
    evidence = ("客户门户 · " + visitor.number) if visitor else text_input(request, "evidence")
    data, files = packet(request)
    available(request.workspace, data, item)
    raw = (
        request.data.getlist("replaces")
        if hasattr(request.data, "getlist")
        else request.data.get("replaces", [])
    )
    if not isinstance(raw, list):
        raise ValidationError("请逐项选择要替换的附件。")
    replace = {positive_id(x) for x in raw}
    current = {f.pk: f for f in item.attachments.all() if not f.replaced_by_id}
    if visitor:
        allowed = set(
            item.attachments.filter(
                models.Q(reply=None) | models.Q(reply__portal=visitor)
            ).values_list("pk", flat=True)
        )
        if replace - allowed:
            raise ValidationError("请核对要替换的附件。")
    if replace - current.keys() or (replace and not files):
        raise ValidationError("只能用新文件替代当前委托的有效附件。")
    known = {old.checksum for old in current.values()}
    if data["source_name"]:
        files = [f for f in files if f["checksum"] not in known]
        if replace and not files:
            raise ValidationError("请选择含新附件的补件邮件。")
    if any(f["checksum"] in known for f in files):
        raise Conflict("来件含已有有效附件，请核对原件。")
    reply = EnquiryReply.objects.create(
        workspace=request.workspace,
        enquiry=item,
        edition=item.edition + 1,
        received_by=getattr(request, "member", None),
        portal=visitor,
        previous=item.fields,
        evidence=evidence,
        **data,
    )
    for id in replace:
        revise(current[id], replaced_by=reply)
    fields, candidates = merge(item, reply, files, [current[id] for id in replace])
    attach(request, item, files, reply)
    prior = item.reviewed_by_id
    revise(
        item,
        edition=reply.edition,
        reviewed_at=None,
        reviewed_by=None,
        state="new",
        fields=fields,
        candidates=candidates,
    )
    record_event(
        request,
        item,
        "supplement",
        edition=reply.edition,
        reply=reply.pk,
        replaced=sorted(replace),
        checksum=reply.source_hash,
        attachments=len(files),
        previous_review=prior,
        previous=reply.previous,
        reason=evidence,
    )
    from .sales.service import supplement

    supplement(request, item, reply)
    for task in Task.objects.filter(
        workspace=item.workspace, originating_brief__enquiry=item, completed_at=None
    ):
        if task.customer_draft:
            revise(task, customer_draft={})
            record_event(request, task, "retire_draft", enquiry=item.number, reply=reply.pk)
    for quote in item.quotes.exclude(state="void"):
        record_event(request, quote, "amended_source", enquiry=item.number, edition=item.edition)

    return reply


def require_current(quote):
    if quote.source_changed:
        raise Conflict("客户已经补充委托。请作废旧报价并按复核后的资料重新报价。")
