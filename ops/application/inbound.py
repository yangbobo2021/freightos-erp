# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify a signed intake decision at the original filing boundary."""

import hashlib

from django.core import signing
from rest_framework.exceptions import ValidationError

from ..access import DESK, FINANCE, OPERATIONS, Conflict, record_event, require
from ..air.common import PLANNING
from ..files import MAX_TEXT, limited
from ..records import text_input

VERSION = "intake-4"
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
        VERSION,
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
        version_used=VERSION,
        medium="eml" if name.lower().endswith(".eml") else "file" if name else "paste",
        source=review["source"][-1],
        suggested=review["suggested"],
        selected=route,
        reasons=review["lines"],
        warnings=review["flags"],
        reason=note,
        part=getattr(target, "source_part", None),
    )
