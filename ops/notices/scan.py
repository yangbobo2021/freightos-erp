# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read one unresolved attachment without replacing any existing evidence."""

from types import SimpleNamespace

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .. import vision
from ..access import Conflict
from ..files import MAX_TEXT, parse_email, read_file
from .intake import ensure_source


def extract(item, index):
    ensure_source(item)
    index = serializers.IntegerField(min_value=0, max_value=len(item.sections) - 1).run_validation(
        index
    )
    part = item.sections[index]
    if (
        item.actions.exists()
        or item.calls.exists()
        or item.proofs.exists()
        or part["kind"] != "unread"
        or not part["checksum"]
    ):
        raise Conflict("只能在首次变更前读取尚未识别的附件。")
    original = bytes(item.data)
    if item.filename.lower().endswith(".eml"):
        _, files = parse_email(original)
    else:
        files = [read_file(item.filename, original)]
    file = next(
        (f for f in files if (f["filename"], f["checksum"]) == (part["name"], part["checksum"])),
        None,
    )
    if not file:
        raise Conflict("承运通知原件校验失败，请联系主管核实。")
    data = vision.recognize(SimpleNamespace(data=file["data"], mime=file["mime"]), keys=())
    if sum(len(s["text"]) for s in item.sections) + len(data["text"]) > MAX_TEXT:
        raise ValidationError("承运通知文字合计超过 6 万字，请分开核对。")
    return index, dict(
        part, kind="document", text=data["text"], **vision.summary(data, positions=True)
    )
