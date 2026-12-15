# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One read-only orientation step. The owning workflows authorize and record each decision."""

from pathlib import Path

from django.core import signing
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..access import DESK, FINANCE, Scoped, require
from ..air.common import PLANNING
from ..application.inbound import SALT, VERSION, identity, options, original
from ..files import MAX_TEXT, parse_email, read_file
from . import triage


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
        version=VERSION,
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
