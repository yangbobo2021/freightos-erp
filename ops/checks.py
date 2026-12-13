# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal, InvalidOperation

FIELDS = ("packages", "weight", "volume", "shipper", "consignee", "hbl", "origin", "destination")
NUMERIC = {"packages", "weight", "volume"}


def normalize(key, value):
    raw = str(value).strip()
    if key in NUMERIC:
        try:
            numeric = Decimal(raw.replace(",", ""))
            if numeric.is_finite():
                return numeric
        except InvalidOperation:
            pass
    return " ".join(raw.upper().split())


def discrepancies(job):
    return document_differences(
        job,
        [(d.number, d.fields) for d in job.documents.all() if not d.archived_reason],
    )


def document_differences(job, evidence):
    if not any(fields for _, fields in evidence):
        return []
    results = []
    for key in FIELDS:
        values = []

        def add(source, value):
            if value is not None and str(value).strip():
                values.append({"source": source, "value": str(value)})

        add(job.number, getattr(job, key))
        for number, fields in evidence:
            add(number, fields.get(key))
        if len({normalize(key, row["value"]) for row in values}) > 1:
            results.append({"field": key, "values": values})
    return results
