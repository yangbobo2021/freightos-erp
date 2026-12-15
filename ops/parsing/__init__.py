# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Trace proposed freight data to short spans in the source, not a synthesized answer."""

from dataclasses import dataclass, field
from decimal import InvalidOperation

from rest_framework.exceptions import ValidationError

from ..checks import normalize

# One character in the original corresponds to one character in the folded line.
# Keep a full-width comma distinct from a thousands separator.
WIDTH = str.maketrans(
    {
        **{i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)},
        ord("，"): ";",
        ord("³"): "3",
        ord("　"): " ",
        ord("\u00a0"): " ",
        ord("−"): "-",
    }
)
MAX_CHOICES = 12


@dataclass
class Evidence:
    validate: object
    keys: tuple
    options: dict = field(default_factory=dict)
    seen: dict = field(default_factory=dict)

    def line(self, number, raw):
        return Line(self, number, raw, raw.translate(WIDTH))

    def add(self, key, row):
        if key not in self.keys:
            return
        try:
            value = self.validate({key: row["value"]}, [key]).get(key)
        except (ValidationError, InvalidOperation):
            return
        if not value:
            return
        canonical = normalize(key, value)
        seen = self.seen.setdefault(key, set())
        if canonical in seen:
            return
        bucket = self.options.setdefault(key, [])
        if len(bucket) >= MAX_CHOICES:
            bucket[-1]["truncated"] = True
            return
        seen.add(canonical)
        row["value"] = value
        bucket.append(row)

    def ordered(self):
        return {key: self.options[key] for key in self.keys if key in self.options}


@dataclass(frozen=True)
class Line:
    evidence: Evidence
    number: int
    raw: str
    text: str

    def emit(self, key, value, start, end, **metadata):
        fragment = self.raw[start:end].strip()
        if fragment:
            self.evidence.add(
                key, dict(value=value, line=self.number, fragment=fragment[:220], **metadata)
            )
