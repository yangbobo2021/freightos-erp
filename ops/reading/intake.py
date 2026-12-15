# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One read-only orientation step. The owning workflows authorize and record each decision."""

import hashlib
from pathlib import Path

from django.core import signing
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..access import DESK, FINANCE, OPERATIONS, Conflict, Scoped, record_event, require
from ..air.common import PLANNING
from ..files import MAX_TEXT, limited, parse_email, read_file
from ..records import text_input
from . import triage

ROLES = dict(
    inbox=DESK, air=PLANNING, ocean=OPERATIONS, pod=PLANNING, remit=FINANCE, payable=FINANCE
)
SALT = "portfold.inbound.review"


def stale():
    return Conflict("来件、岗位或建议已变更，请重新核对办理方式。")


def options(req):
    return [k for k, roles in ROLES.items() if req.member.role in roles]


def identity(req, name, raw):
    return [
        triage.VERSION,
        req.workspace.pk,
        req.member.pk,
        req.member.version,
        req.member.role,
        options(req),
        name,
        hashlib.sha256(raw).hexdigest(),
    ]


def original(req, route=None):
    docs = req.FILES.getlist("file")
    text = req.data.get("text" if route == "payable" else "body", "")
    if not isinstance(text, str) or "\0" in text:
        raise ValidationError("请提交一份来件原文或文件。")
    if req.FILES:
        if len(req.FILES) != 1 or len(docs) != 1 or text:
            raise ValidationError("请提交一份来件原文或文件。")
        upload = docs[0]
        if len(upload.name) > 200:
            raise ValidationError("文件名不能超过 200 个字符。")
        upload.seek(0)
        raw = limited(upload)
        upload.seek(0)
        return upload.name, raw
    if not text.strip() or len(text) > MAX_TEXT:
        raise ValidationError("来件原文须为一到六万字。")
    return "", text.encode()


def proposal(req):
    require(req, (*DESK, *FINANCE, *PLANNING))
    name, raw = original(req)
    warnings = set()
    parts = []

    def add(kind, filename, text, part=None, checksum=None):
        if len(text) >= MAX_TEXT:
            warnings.add("limit")
        if Path(filename).suffix.lower() in (".xlsx", ".pdf"):
            warnings.add("pages")
        info = dict(kind=kind, filename=filename, text=text, part=part, checksum=checksum)
        parts.append(info)

    def attachment(item, part):
        add("document", item["filename"], item["text"], part, item["checksum"])

    eml = name.lower().endswith(".eml")
    if eml:
        mail, files = parse_email(raw, subject_fallback=False)
        add("subject", "", mail["subject"])
        add("body", "", mail["body"], 0 if mail["body"] else None)
        for i, f in enumerate(files, 1):
            attachment(f, i)
    elif name:
        attachment(read_file(name, raw), None)
    else:
        add("body", "", raw.decode())
    if sum(len(p["text"]) for p in parts) > MAX_TEXT:
        raise ValidationError("来件可读内容合计超过六万字，请分开核对。")
    available = options(req)
    suggested, choices = triage.rank(parts, available, warnings)
    if eml and "payable" in available and not any(p["part"] is not None for p in parts):
        choices = [s for s in choices if s["route"] != "payable"]
        if suggested == "payable":
            suggested = None
        warnings.add("unread")
    # Retain positions, not quotes or original financial data, in the signed routing receipt.
    lines = {
        c["route"]: [[v["kind"], v["section"], v["line"]] for v in c["marks"]]
        for c in choices
        if c["marks"]
    }
    actor = identity(req, name, raw)
    stamp = signing.dumps(
        dict(
            source=actor,
            available=[c["route"] for c in choices],
            suggested=suggested,
            lines=lines,
            flags=sorted(warnings),
        ),
        salt=SALT,
        compress=True,
    )
    return dict(
        filename=name,
        eml=eml,
        checksum=actor[-1],
        size=len(raw),
        version=triage.VERSION,
        sections=parts,
        suggested=suggested,
        choices=choices,
        warnings=sorted(warnings),
        stamp=stamp,
    )


class Triage(Scoped, APIView):
    readonly_post = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "intake"

    def post(self, request):
        return Response(proposal(request))


def trace(req, route, target):
    if "route_stamp" not in req.data:
        return
    require(req, ROLES[route])
    token = req.data.get("route_stamp")
    if not isinstance(token, str) or not token.isascii() or len(token) > 6000:
        raise stale()
    try:
        review = signing.loads(token, salt=SALT)
    except signing.BadSignature as error:
        raise stale() from error
    name, raw = original(req, route)
    if (
        review["source"] != identity(req, name, raw)
        or route not in review["available"]
        or req.data.get("route_choice") != route
    ):
        raise stale()
    checked = req.data.get("route_checked")
    if checked is not True and checked != "true":
        raise ValidationError("请确认来件的用途和办理范围。")
    note = text_input(req, "route_reason", 300, required=review["suggested"] != route)
    record_event(
        req,
        target,
        "route_inbound",
        version_used=triage.VERSION,
        medium="eml" if name.lower().endswith(".eml") else "file" if name else "paste",
        source=review["source"][-1],
        suggested=review["suggested"],
        selected=route,
        reasons=review["lines"],
        warnings=review["flags"],
        reason=note,
        part=getattr(target, "source_part", None),
    )
