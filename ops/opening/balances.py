# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate each old invoice against its counterparty, source key and remaining debt."""

import json
import re
from collections import defaultdict
from decimal import Context, Decimal, DecimalException
from itertools import batched

from django.db import connection
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..billing import lock
from ..billing.identity import identity, key
from ..billing.models import BillCredit, FreightBill
from ..imports import read_table
from ..localization import english, error_fields
from ..localization import message as localized
from ..models import Charge, Customer
from ..money import formatted, require_amount
from .models import OpeningBalance
from .posting import apply as apply
from .posting import release as release
from .posting import reserve as reserve

KIND = "balances"
COLUMNS = {
    "external": "原记录号",
    "party_number": "港序单位编号",
    "party": "往来方名称",
    "direction": "方向",
    "invoice": "原账单号",
    "issued_on": "原开立日",
    "due_on": "原到期日",
    "currency": "币种",
    "original": "原单金额",
    "settled": "已结金额",
    "credits": "已抵减金额",
    "balance": "转入余额",
    "item": "项目",
    "job_reference": "原业务编号",
}
REQUIRED = set(COLUMNS) - {"credits", "job_reference"}
AMOUNTS = ("original", "settled", "credits", "balance")


def money():
    return serializers.DecimalField(max_digits=17, decimal_places=3, min_value=Decimal(0))


class Entry(serializers.Serializer):
    external = serializers.CharField(max_length=120)
    party_number = serializers.CharField(max_length=22)
    party = serializers.CharField(max_length=160)
    direction = serializers.ChoiceField(choices=("AR", "AP"))
    invoice = serializers.CharField(max_length=100)
    issued_on = serializers.DateField()
    due_on = serializers.DateField()
    currency = serializers.CharField(max_length=3)
    original = money()
    settled = money()
    credits = serializers.DecimalField(
        max_digits=17, decimal_places=3, min_value=Decimal(0), default=Decimal(0)
    )
    balance = money()
    item = serializers.CharField(max_length=100)
    job_reference = serializers.CharField(max_length=120, required=False, default="")

    def validate(self, d):
        currency = d["currency"].upper()
        if (
            d["issued_on"].year < 1900
            or d["issued_on"] > self.context["cutoff"]
            or d["due_on"] < d["issued_on"]
        ):
            raise ValidationError("原开立日不能晚于交接日或原到期日。")
        for name in AMOUNTS:
            amount = require_amount(d[name], currency, positive=name in ("original", "balance"))
            # The SQLite adapter materializes a 15-digit decimal before quantizing.
            if connection.vendor == "sqlite" and (
                Context(prec=15).create_decimal_from_float(float(amount)).quantize(amount) != amount
                or Decimal(str(float(amount))) != amount
            ):
                raise ValidationError("金额超过本机存储精度，请在服务器核对迁入。")
        if d["original"] - d["settled"] - d["credits"] != d["balance"]:
            raise ValidationError("原单金额减已结及已抵减金额必须等于转入余额。")
        client = self.context["parties"].get(d["party_number"].upper())
        if (
            not client
            or not client.active
            or client.duplicate_of_id
            or key(client.name) != key(d["party"])
        ):
            raise ValidationError("请核对本机构启用中的单位编号与往来方名称。")
        d.update(
            currency=currency,
            party=client.name,
            party_number=client.number,
            customer=client.pk,
            customer_version=client.version,
        )
        return d


def occupied(ws, rows, own):
    sources = {r["source_key"] for r in rows}
    signatures = {r["identity"] for r in rows}
    conflicts = set()
    duplicates = set()
    imports = OpeningBalance.objects.filter(workspace=ws, active=True)
    if own is not None:
        imports = imports.exclude(batch=own)
    for ids in batched(sources, 400):
        duplicates.update(imports.filter(source_key__in=ids).values_list("source_key", flat=True))
    for ids in batched(signatures, 400):
        for q in (
            imports,
            FreightBill.objects.filter(workspace=ws),
            BillCredit.objects.filter(workspace=ws, state__in=["pending", "approved"]),
        ):
            conflicts.update(q.filter(identity__in=ids).values_list("identity", flat=True))
    # Old individual charges have no normalized hash. Compare normalized values
    # including full-width text and case variants on both database engines.
    if signatures:
        existing = (
            Charge.objects.filter(workspace=ws, opening_balance__isnull=True)
            .exclude(invoice="")
            .exclude(state="estimated")
        )
        for side, party, invoice in existing.values_list(
            "direction", "party", "invoice"
        ).iterator():
            code = identity(side, party, invoice)
            if code in signatures:
                conflicts.add(code)
    return duplicates, conflicts


def errors_for(form, columns):
    labels = {} if english() else columns
    return " · ".join(
        (labels.get(k, k) + " " if k != "non_field_errors" else "") + str(v[0])
        for k, v in error_fields(form.errors).items()
    )


def analyze(request, details, name, data, own=None):
    lock.check(request, details["cutoff"])
    raw = read_table(name, data, COLUMNS, REQUIRED)
    numbers = {row.get("party_number", "").upper() for _, row in raw}
    context = {
        "cutoff": details["cutoff"],
        "parties": {
            c.number: c
            for block in batched(numbers, 400)
            for c in Customer.objects.filter(workspace=request.workspace, number__in=block)
        },
    }
    issues = []
    rows = []
    for n, row in raw:
        row["direction"] = {"应收": "AR", "应付": "AP"}.get(
            row.get("direction"), row.get("direction", "").upper()
        )
        form = Entry(data=row, context=context)
        if not form.is_valid():
            issues.append(dict(row=n, message=errors_for(form, COLUMNS)))
            continue
        fields = form.validated_data
        direction = fields["direction"]
        fields["identity"] = identity(direction, fields["party"], fields["invoice"])
        fields["source_key"] = identity(direction, details["system"], fields["external"])
        for col in AMOUNTS:
            fields[col] = formatted(fields[col], fields["currency"])
        for col in ("issued_on", "due_on"):
            fields[col] = fields[col].isoformat()
        rows.append(dict(row=n, **fields))
    sources, invoices = occupied(request.workspace, rows, own)
    clean = []
    amounts = defaultdict(lambda: defaultdict(Decimal))
    for row in rows:
        if row["source_key"] in sources or row["identity"] in invoices:
            issues.append(
                dict(
                    row=row["row"],
                    message=localized("原记录或账单号已占用，请核对本批、待审记录及现有账单。"),
                )
            )
            continue
        sources.add(row["source_key"])
        invoices.add(row["identity"])
        clean.append(row)
        group = amounts[row["direction"], row["currency"]]
        group["count"] += 1
        for col in AMOUNTS:
            group[col] += Decimal(row[col])
    totals = [
        dict(
            direction=side,
            currency=currency,
            count=int(values["count"]),
            **{k: formatted(values[k], currency) for k in AMOUNTS},
        )
        for (side, currency), values in sorted(amounts.items())
    ]
    return clean, sorted(issues, key=lambda i: i["row"]), dict(count=len(raw), totals=totals)


def control_totals(raw, summary):
    expected = {r["direction"] + ":" + r["currency"]: r["balance"] for r in summary["totals"]}
    try:
        if isinstance(raw, str) and not raw.lstrip().startswith("{"):
            raise ValueError
        pairs = (
            json.loads(raw, object_pairs_hook=lambda x: x)
            if isinstance(raw, str)
            else list(raw.items())
        )
        provided = dict(pairs)
        if len(provided) != len(pairs) or set(provided) != set(expected):
            raise ValueError
        for name, value in provided.items():
            if (
                not isinstance(value, str)
                or not re.fullmatch(r"[0-9]{1,18}(?:\.[0-9]{1,3})?", value)
                or Decimal(value) != Decimal(expected[name])
            ):
                raise ValueError
    except (AttributeError, ValueError, TypeError, DecimalException) as exc:
        raise ValidationError("请按原系统逐方向、逐币种核实未结总额，控制总数与明细不符。") from exc
    return expected
