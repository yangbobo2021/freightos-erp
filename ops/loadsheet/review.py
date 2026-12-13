# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bind the operator's choice to each active original and to the evidence seen."""

from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..checks import normalize
from ..records import text_input
from .calculation import KEYS, suggestions, summary
from .reader import inspect_blob


def rescan(file):
    if not file.loadsheet:
        raise ValidationError("这份原件没有可核对的装箱表。")
    result = inspect_blob({"mime": file.mime, "data": file.data})
    if not result or file.checksum != result["checksum"] or file.loadsheet != summary(result):
        raise Conflict("装箱原件与识别记录不一致，请重新核实原件。")
    return result


def compare(suggestions, fields):
    return [
        key
        for key, value in suggestions.items()
        if normalize(key, value) != normalize(key, fields.get(key))
    ]


def confirmation(req, files, fields, note_key="sheet_note"):
    active = [
        file for file in files if file.loadsheet and not getattr(file, "replaced_by_id", None)
    ]
    if not active:
        return {}
    expected = {file.loadsheet["digest"] for file in active}
    checked = req.data.get("checked_sheets")
    if not (
        isinstance(checked, list)
        and all(isinstance(d, str) for d in checked)
        and len(checked) == len(active)
        and set(checked) == expected
    ):
        raise ValidationError("请逐份核对装箱表的原件、逐行换算与合计。")
    evidence = []
    manual = False
    for file in active:
        result = rescan(file)
        changed = compare(suggestions(result), fields)
        manual = manual or not result["usable"] or bool(changed)
        evidence.append(
            dict(
                id=file.pk,
                digest=result["digest"],
                checksum=result["checksum"],
                changed=changed,
                problems=result["problem_count"],
                totals=result["totals"],
            )
        )
    note = text_input(req, note_key, 300, False)
    if manual and not note:
        raise ValidationError("装箱表有异常或采用值不同，请说明核实经过。")
    return dict(sheets=evidence, sheet_note=note)


def needs_review(item, facts):
    if not item:
        return False
    active = any(
        file.loadsheet and not file.replaced_by_id
        for file in item.attachments.defer("data", "text")
    )
    return active and (
        not item.reviewed_by_id
        or any(
            normalize(key, item.fields.get(key)) != normalize(key, facts.get(key)) for key in KEYS
        )
    )
