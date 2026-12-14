# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An invoice review uses one selected part of an email. The separate mail stays in finance."""

from hashlib import sha256

from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..documents import download
from ..files import MAX_TEXT, limited, parse_email, read_file
from ..records import text_input
from .models import SupplierEnvelope


def receive(req):
    upload = req.FILES.get("file")
    if not upload:
        return read_file("supplier.txt", text_input(req, "text", MAX_TEXT).encode())
    if len(req.FILES.getlist("file")) != 1 or len(req.FILES) != 1 or req.data.get("text"):
        raise ValidationError("请提交一份供应商原件。")
    if len(upload.name) > 200:
        raise ValidationError("文件名不能超过 200 个字符。")
    raw = limited(upload)
    if not upload.name.lower().endswith(".eml"):
        return read_file(upload.name, raw)
    if not req.data.get("route_stamp"):
        raise ValidationError("请先核对来件并选定供应商原件。")
    mail, files = parse_email(raw, subject_fallback=False)
    n = str(req.data.get("source_part"))
    if n == "0" and mail["body"]:
        part = read_file("supplier-message.txt", mail["body"].encode())
    elif n in {str(i) for i in range(1, len(files) + 1)}:
        part = dict(files[int(n) - 1])
        part.pop("kind", None)
    else:
        raise ValidationError("请选择来件正文或一份供应商附件。")
    env, new = SupplierEnvelope.objects.get_or_create(
        workspace=req.workspace,
        checksum=sha256(raw).hexdigest(),
        defaults=dict(data=raw, filename=upload.name),
    )
    if not new and bytes(env.data) != raw:
        raise Conflict("供应商资料校验失败，请联系主管核实。")
    return dict(**part, envelope=env, source_part=int(n))


def describe(p):
    if p.envelope_id:
        if p.envelope.workspace_id != p.workspace_id:
            raise Conflict("供应商资料校验失败，请联系主管核实。")
        return dict(part=p.source_part, filename=p.envelope.filename, checksum=p.envelope.checksum)


def checked(p, *, message=False):
    from django.http import Http404

    if message and not p.envelope_id:
        raise Http404
    source = p.envelope if message else p
    if (
        source.workspace_id != p.workspace_id
        or sha256(bytes(source.data)).hexdigest() != source.checksum
    ):
        raise Conflict("供应商资料校验失败，请联系主管核实。")
    return download(source)
