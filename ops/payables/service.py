# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A packet only becomes an AP bill after checking the document and the live accruals."""

from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..billing import service as billing
from ..foundation.fingerprints import digest
from ..localization import message as localized
from ..models import Charge
from ..money import formatted, require_amount
from . import distribute
from .extract import FIELDS, LINE
from .match import recommend
from .models import SupplierLink
from .scope import Pool


class Observed(serializers.Serializer):
    ref = serializers.CharField(max_length=160, allow_blank=True, default="")
    item = serializers.CharField(max_length=100)
    amount = serializers.DecimalField(17, 3, min_value=Decimal("0.001"))
    tax = serializers.DecimalField(17, 3, min_value=Decimal(0), default=Decimal(0))


class Document(serializers.Serializer):
    vendor = serializers.CharField(max_length=160)
    reference = serializers.CharField(max_length=100)
    currency = serializers.CharField(max_length=3, min_length=3)
    issue_on = serializers.DateField()
    due_on = serializers.DateField()
    total = serializers.DecimalField(19, 3, min_value=Decimal("0.001"))
    tax_total = serializers.DecimalField(19, 3, min_value=Decimal(0), required=False)
    lines = Observed(many=True, allow_empty=False, max_length=100)


class Choice(serializers.Serializer):
    charge = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    version = serializers.IntegerField(min_value=1, required=False)
    reason = billing.note()
    allocation = distribute.Confirmed(required=False)

    def validate(self, d):
        if "allocation" in d:
            if "charge" in d or "version" in d or not d["reason"]:
                raise ValidationError("分摊行需填写核对依据，不能同时指定单笔费用。")
        elif not ("charge" in d and "version" in d):
            raise ValidationError("请逐行核对供应商项目。")
        return d


class Commit(serializers.Serializer):
    snapshot = serializers.CharField(max_length=64)
    choices = Choice(many=True, allow_empty=False, max_length=100)
    evidence = serializers.CharField(max_length=300)


def unlocked(packet):
    if (
        packet.port_reviews.exclude(calculation__assessment__state="void").exists()
        or packet.archived_reason
        or packet.results.exclude(bill__state="cancelled").exists()
        or packet.corrections.filter(state__in=("approved", "pending")).exists()
    ):
        raise ValidationError("该原件已归档或已关联账单，退回的账单请先撤销再重核。")


def verified(data):
    if isinstance(data, dict):
        data = data.copy()
        if data.get("tax_total") == "":
            data.pop("tax_total")
        if isinstance(data.get("lines"), list):
            data["lines"] = [
                dict(row, tax="0") if isinstance(row, dict) and row.get("tax") == "" else row
                for row in data["lines"]
            ]
    form = Document(data=data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    if d["issue_on"] > timezone.localdate() or d["due_on"] < d["issue_on"]:
        raise ValidationError("请核对供应商账单日和到期日。")
    code = d["currency"] = d["currency"].upper()
    total = tax = Decimal(0)
    for i, row in enumerate(d["lines"], 1):
        total += require_amount(row["amount"], code)
        tax += require_amount(row["tax"], code, positive=False)
        if row["amount"] < row["tax"]:
            raise ValidationError(localized("供应商账单第 {0} 行税额超过含税金额。", i))
        for k in ("amount", "tax"):
            row[k] = formatted(row[k], code)
    if total != d["total"] or d.get("tax_total", tax) != tax:
        raise ValidationError(
            localized(
                "明细合计 {0} {1}，内含税 {2}，与原单不符。",
                code,
                formatted(total, code),
                formatted(tax, code),
            )
        )
    d.update(total=formatted(total, code), tax_total=formatted(tax, code))
    return {**d, "issue_on": str(d["issue_on"]), "due_on": str(d["due_on"])}


def changed(extracted, d):
    def different(k, old, new):
        if k in ("total", "tax_total", "tax", "amount"):
            if not old and k in ("tax_total", "tax"):
                return k == "tax" and Decimal(new) != 0
            try:
                return not Decimal(old).is_finite() or Decimal(old) != Decimal(new)
            except (InvalidOperation, TypeError):
                return True
        return old != new

    fields = [k for k in FIELDS if different(k, extracted[k], d[k])]
    if len(extracted["lines"]) != len(d["lines"]):
        fields.append("rows")
    elif any(
        different(k, x[k], y[k])
        for x, y in zip(extracted["lines"], d["lines"], strict=True)
        for k in LINE
    ):
        fields.append("lines")
    return fields


def propose(req, packet):
    unlocked(packet)
    if packet.kind != "invoice":
        raise ValidationError("请从供应商贷项流程匹配原账单。")
    data = verified(req.data.get("document", {}))
    ranked = recommend(req.workspace, data)
    proposal = dict(
        document=data, **ranked, amended=changed(packet.extracted, data), method=packet.method
    )
    return dict(**proposal, snapshot=digest((packet.pk, packet.checksum, packet.version, proposal)))


def assignments_for(req, packet, doc, choices):
    if len(choices) != len(doc["lines"]):
        raise ValidationError("请逐行核对供应商项目。")
    ids = {
        i
        for choice in choices
        for i in (
            [choice["charge"]]
            if "charge" in choice
            else [p["charge"] for p in choice["allocation"]["picks"]]
        )
    }
    if len(ids) > 100:
        raise ValidationError("一张应付账单最多关联 100 笔不同的费用。")
    pool = Pool(req, packet, doc)
    assigned = []
    counts = Counter()
    for i, c in enumerate(choices, 1):
        if selection := c.get("allocation"):
            allocation = distribute.confirm(pool, i, selection)
            assigned.append(dict(accepted=False, allocation=allocation, reason=c["reason"]))
            counts.update(p["charge"] for p in allocation["parts"])
        else:
            assigned.append(c)
            counts[c["charge"]] += 1
    return assigned, counts


def merge(req, packet, doc, ranked, choices):
    groups = defaultdict(list)
    choices, counts = assignments_for(req, packet, doc, choices)
    charges = Charge.objects.filter(
        workspace=req.workspace, direction="AP", currency=doc["currency"], party=doc["vendor"]
    ).in_bulk(counts)
    if charges.keys() != counts.keys():
        raise ValidationError("所选应付费用不属于当前公司、供应商或原币。")
    assignments = []
    for i, (row, option, choice) in enumerate(zip(doc["lines"], ranked, choices, strict=True), 1):
        if a := choice.get("allocation"):
            for part in a["parts"]:
                groups[part["charge"]].append((i, part, choice["reason"]))
            assignments.append(choice)
            continue
        c = charges[choice["charge"]]
        if c.version != choice["version"]:
            raise Conflict("原预估已变化，请重新匹配。")
        reason = choice["reason"]
        if (
            counts[c.pk] > 1 or c.pk != option["proposed"] or Decimal(row["amount"]) != c.amount
        ) and not reason:
            raise ValidationError(
                localized("第 {0} 行涉及手选、合并或预估偏差，请写明核实依据。", i)
            )
        groups[c.pk].append((i, row, reason))
        assignments.append(
            dict(
                **choice,
                item=c.item,
                number=c.number,
                estimate=formatted(c.amount, c.currency),
                accepted=c.pk == option["proposed"],
            )
        )
    combined = []
    for pk, rows in groups.items():
        c = charges[pk]
        reason = " / ".join(dict.fromkeys(r[2] for r in rows if r[2]))
        if len(reason) > 300:
            reason = "见供应商原单的逐行核实依据"
        combined.append(
            dict(
                charge=pk,
                version=c.version,
                amount=sum(Decimal(r[1]["amount"]) for r in rows),
                tax=sum(Decimal(r[1]["tax"]) for r in rows),
                reason=reason,
            )
        )
    return combined, assignments


def submit(req, packet):
    form = Commit(data=req.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    proposal = propose(req, packet)
    if proposal["snapshot"] != data["snapshot"]:
        raise Conflict("原单、预估或候选已变化，请重新匹配。")
    d = proposal["document"]
    combined, assigned = merge(req, packet, d, proposal["rows"], data["choices"])
    payload = dict(
        reference=d["reference"],
        issue_on=d["issue_on"],
        due_on=d["due_on"],
        evidence=packet.number,
        lines=combined,
        submit=True,
    )
    b = billing.draft(req, payload=payload)
    SupplierLink.objects.create(
        workspace=req.workspace,
        actor=req.member,
        source=packet,
        bill=b,
        method=packet.method,
        checked=d,
        proposal={"extraction": packet.extracted, "matching": proposal},
        assignments=assigned,
        evidence=data["evidence"],
    )
    revise(packet)
    record_event(
        req,
        packet,
        "reconcile",
        bill=b.number,
        amended=proposal["amended"],
        accepted=sum(s["accepted"] for s in assigned),
        method=packet.method,
        items=len(assigned),
        allocations=sum("allocation" in s for s in assigned),
        charges=len(combined),
    )
    return b
