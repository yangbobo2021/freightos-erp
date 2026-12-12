# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile an assessed tax document without substituting estimated values."""

import csv
import io
from collections import defaultdict
from decimal import Decimal
from statistics import median

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..boards.freight import canonical_digest, ensure
from ..money import formatted, require_amount, rounded
from . import calculation
from .models import DutyNotice

METHODS = {
    "direct": "客户直付|Customer pays directly",
    "advance": "货代垫付|Forwarder advance",
    "defer": "使用递延账户|Agent deferment account",
}
OPEN = ("draft", "active", "issued")
STATUS = {
    "draft": "待复核|Review",
    "active": "待办理|Ready",
    "issued": "已办理|Processed",
    "rejected": "已退回|Rejected",
    "void": "已撤销|Voided",
}
ACTIONS = {
    "new": "送审|Created",
    "review": "复核|Reviewed",
    "dispute": "提出异议|Disputed",
    "resolve": "确认原单|Confirmed",
    "post": "办理收付|Processed",
    "void": "撤销|Voided",
}


def parse(doc):
    content = doc.text.lstrip("\ufeff").strip()
    if not content:
        return []
    raw = content.splitlines()[0]
    sep = next((ch for ch in (",", "\t", "|", ";") if ch in raw), ",")
    try:
        reader = csv.reader(io.StringIO(content), delimiter=sep, strict=True)
        keys = [x.casefold().strip() for x in next(reader)]
        if sorted(keys) != ["amount", "credit", "item", "tax"]:
            return []
        lines = []
        for n, row in enumerate(reader, 2):
            if not row:
                continue
            ensure(len(row) == 4 and len(row[0]) < 100, f"税单第 {n} 行列数或内容错误。")
            ensure(len(lines) < 1500, "单份逐项核对最多 1500 个税项。")
            lines.append(dict(zip(keys, [x.strip() for x in row], strict=True)))
        return lines
    except (StopIteration, csv.Error) as exc:
        raise ValidationError("税单表格格式不完整。") from exc


def check(run, doc):
    ensure(run.state == "active", "请先核定估算。")
    entry = run.revision.entry
    ensure(
        doc.shipment_id == entry.shipment_id
        and doc.kind == "other"
        and not doc.archived_reason
        and doc.reviewed_by_id,
        "请提供本票已核实的其他类税单原件。",
    )
    return calculation.recheck(run)


def forecast(result):
    return {(i["seq"], m["key"]): m for i in result["items"] for m in i["taxes"]}


def read(run, doc):
    projection = check(run, doc)
    imported = parse(doc)
    rows = imported or [dict(item=key[0], tax=key[1]) for key in forecast(projection)]
    ensure(len(rows) <= 1500, "请先拆分申报。")
    return dict(
        run=run.pk,
        document=doc.pk,
        currency=run.currency,
        items=rows,
        snapshot=canonical_digest(
            run.pk, run.version, run.digest, doc.pk, doc.version, doc.checksum, rows
        ),
    ), bool(imported)


def history(run):
    e = run.revision.entry
    # Never mix owners, jurisdictions, directions or currencies. Each prior notice casts at most one vote per key.
    instances = (
        DutyNotice.objects.filter(
            workspace=run.workspace,
            state="issued",
            disputed=False,
            currency=run.currency,
            run__revision__entry__shipment__customer=e.shipment.customer,
            run__revision__entry__jurisdiction=e.jurisdiction,
            run__revision__entry__flow=e.flow,
        )
        .exclude(run__revision__entry=e)
        .order_by("-issued", "-pk")
        .only("result", "number")[:150]
    )
    seen = defaultdict(list)
    for doc in instances:
        parts = defaultdict(lambda: [Decimal(0), Decimal(0)])
        for item in doc.result["items"]:
            for tax in item["taxes"]:
                key = (item["code"], item["origin"], item["preference"], tax["key"])
                parts[key][0] += Decimal(tax["estimated"])
                parts[key][1] += Decimal(tax["amount"])
        for key, (expected, actual) in parts.items():
            if expected > 0 and len(seen[key]) < 25:
                seen[key].append((doc.number, (actual - expected) / expected * 100))
    return seen


def signal(example, delta):
    if len(example) < 3:
        return {}
    vals = [v for n, v in example]
    ref = median(vals)
    mad = median(abs(v - ref) for v in vals)
    return dict(
        n=len(vals),
        examples=[n for n, v in example[:4]],
        median=str(rounded(ref, 2)),
        shift=abs(delta - ref) > max(Decimal(5), 6 * mad),
        changed=sum(v != 0 for v in vals),
    )


def summarize(run, expected, actual, ccy):
    rows = []
    alerts = []
    reference = history(run)
    totals = defaultdict(Decimal)
    levies = defaultdict(Decimal)
    for original in run.result["items"]:
        taxes = []
        tax = credit = Decimal(0)
        for part in original["taxes"]:
            key = (original["seq"], part["key"])
            info = expected[key]
            collected, deductible = actual[key]
            tax += collected
            credit += deductible
            delta = collected - Decimal(info["amount"])
            levies[part["key"]] += collected
            if Decimal(info["amount"]) > 0:
                peer = (original["code"], original["origin"], original["preference"], part["key"])
                prior = signal(reference.get(peer, []), delta * 100 / Decimal(info["amount"]))
                if prior:
                    alerts.append(dict(seq=original["seq"], key=part["key"], **prior))
            taxes.append(
                dict(
                    key=part["key"],
                    kind=part["kind"],
                    estimated=part["amount"],
                    estimated_credit=part["recoverable"],
                    amount=formatted(collected, ccy),
                    credit=formatted(deductible, ccy),
                    delta=formatted(delta, ccy),
                )
            )
        cash = Decimal(original["billed"]) + Decimal(original["inland"]) + tax
        landed = cash - credit
        ensure(landed >= 0, "税单复核后成本为负，请核对相关调整。")
        data = dict(tax=tax, credit=credit, cash=cash, landed=landed)
        for k, v in data.items():
            totals[k] += v
        rows.append(
            {
                **{
                    k: original[k]
                    for k in (
                        "seq",
                        "item",
                        "code",
                        "origin",
                        "sku",
                        "description",
                        "quantity",
                        "unit",
                        "invoice",
                        "position",
                        "preference",
                    )
                },
                "taxes": taxes,
                "estimated": original["landed"],
                "landed_unit": str(rounded(landed / Decimal(original["quantity"]), 8)),
                **{k: formatted(v, ccy) for k, v in data.items()},
            }
        )
    return dict(
        estimate=run.digest,
        currency=ccy,
        items=rows,
        levies={k: formatted(v, ccy) for k, v in levies.items()},
        totals={
            k: formatted(require_amount(v, ccy, positive=False), ccy) for k, v in totals.items()
        },
    ), alerts


def reconcile(d):
    run = d["run"]
    ccy = run.currency
    doc = d["document"]
    result = check(run, doc)
    entry = run.revision.entry
    ensure(not entry.authority_ref or d["entry_ref"] == entry.authority_ref, "请核对申报受理号。")
    ensure(ccy == d["currency"], "税单与原计征币种不一致。")
    ensure(d["issued"] <= timezone.localdate() and d["due"] >= d["issued"], "请核对税单日期。")
    if d["method"] == "defer":
        ensure(d["account"], "请核实递延账户与授权。")
    expected = forecast(result)
    actual = {}
    different = False
    for line in d["items"]:
        key = line["item"], line["tax"]
        ensure(
            key in expected and key not in actual, "申报项或税目重复或不在原估算中，请核对方案。"
        )
        amount = require_amount(line["amount"], ccy, positive=False)
        credit = require_amount(line["credit"], ccy, positive=False)
        ensure(0 <= credit <= amount, "可回收金额不可超出本项税额。")
        actual[key] = (amount, credit)
        row = expected[key]
        if (amount, credit) != (Decimal(row["amount"]), Decimal(row["recoverable"])):
            different = True
    ensure(actual.keys() == expected.keys(), "请逐项提供实际税额，零金额也须保留。")
    ensure(
        sum(a for a, c in actual.values()) == require_amount(d["total"], ccy, positive=False),
        "实际税额合计与税单不符。",
    )
    parsed = parse(doc)
    if parsed:
        normalized = [
            [str(i), k, formatted(a, ccy), formatted(c, ccy)] for (i, k), (a, c) in actual.items()
        ]
        source = [[x["item"], x["tax"].upper(), x["amount"], x["credit"]] for x in parsed]
        try:
            source = [
                [
                    str(int(i)),
                    k,
                    formatted(require_amount(a, ccy, positive=False), ccy),
                    formatted(require_amount(c, ccy, positive=False), ccy),
                ]
                for i, k, a, c in source
            ]
        except (ArithmeticError, ValueError) as exc:
            raise ValidationError("请核实原件的数值内容。") from exc
        different = different or sorted(normalized) != sorted(source)
    ensure(not different or d["variance"], "请核实与原始税单或估算不符的项目，并说明差异。")
    return summarize(run, expected, actual, ccy)


def fingerprint(r):
    return canonical_digest(
        r.result,
        r.run_id,
        r.authority,
        r.reference,
        r.entry_ref,
        r.document_id,
        r.file_version,
        r.document.checksum,
        r.issued,
        r.due,
        r.method,
        r.account,
        r.currency,
        formatted(r.total, r.currency),
        r.variance,
    )
