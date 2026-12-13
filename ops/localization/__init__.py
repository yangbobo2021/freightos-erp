# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Localize validation failures, leaving stored data and successful responses intact."""

import json
import re
from functools import cache
from pathlib import Path

from django.utils.translation import get_language


def english():
    return get_language() == "en"


@cache
def catalog():
    return json.loads(Path(__file__).with_name("en.json").read_text(encoding="utf-8"))


def message(source, *values):
    """Translate a fixed template before inserting record-specific values."""
    template = catalog().get(source, source) if english() else source
    return template.format(*values) if values else template


def error_fields(details):
    if not english():
        return details

    def visit(value):
        if isinstance(value, dict):
            return {field(key): visit(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [visit(item) for item in value]
        if isinstance(value, str):
            return catalog().get(value, value)
        return value

    return visit(details)


def field(key):
    if isinstance(key, str) and (row := re.fullmatch(r"第 (\d+) 行", key)):
        return f"Row {row[1]}"
    return key
