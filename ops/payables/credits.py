# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Apply a supplier credit note as one independently reviewed action across original bills."""

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..billing import credits
from ..billing.identity import check_reference, identity
from ..billing.models import AccountEntry
from ..billing.views import bill_query
from ..foundation.fingerprints import digest
from ..ledger import received
from ..localization import message as localized
from ..money import formatted
from . import match, service
from .models import SupplierCorrection


def checked(packet, raw):
    service.unlocked(packet)
    if packet.kind != "credit" or not isinstance(raw, dict):
        raise ValidationError("请指定供应商贷项通知及原始凭据。")
    if "mixed" in packet.extracted["warnings"]:
        raise ValidationError("原件同时含收费和冲减，请先按方向分拆核对。")
    doc = service.verified(dict(raw, due_on=raw.get("issue_on")))
    original = serializers.CharField(max_length=100)
    for line, source in zip(doc["lines"], raw["lines"], strict=True):
        line["original"] = original.run_validation(source.get("original") or raw.get("original"))
    return doc


def original_id(doc, row):
    return identity("AP", doc["vendor"], row["original"])


def originals(ws, doc):
    ids = {original_id(doc, line) for line in doc["lines"]}
    q = bill_query().filter(
        workspace=ws,
        party=doc["vendor"],
        currency=doc["currency"],
        direction="AP",
        identity__in=ids,
        state__in=("issued", "held"),
    )
    q = q.exclude(funds_lines__active=True)
    bills = {b.identity: b for b in q}
    for i, row in enumerate(doc["lines"], 1):
        b = bills.get(original_id(doc, row))
        if not b:
            raise ValidationError(
                localized(
                    "第 {0} 行未找到同公司、同供应商与币种的可冲减账单，请核对原账单号和付款审批。",
                    i,
                )
            )
        credits.reviewable(b, date.fromisoformat(doc["issue_on"]))
    return bills


def pool(ws, bills):
    available = {
        line.charge_id: (b, line.charge)
        for b in bills.values()
        for line in b.current_lines
        if line.reserved and line.charge.state == "invoiced" and line.charge.shipment_id
    }
    taxes = defaultdict(Decimal)
    for pk, tax in AccountEntry.objects.filter(
        workspace=ws, charge__bill_lines__bill__in=bills.values(), charge__bill_lines__reserved=True
    ).values_list("charge_id", "tax_delta"):
        taxes[pk] += tax
    by_bill = defaultdict(list)
    for pk, (b, c) in available.items():
        paid = received(c)
        net = c.amount - paid
        if net <= 0:
            continue
        fee = match.features(c)
        fee.update(
            bill=b.pk,
            bill_version=b.version,
            invoice=b.reference,
            available=formatted(net, c.currency),
            included_tax=formatted(taxes[pk], c.currency),
            paid=formatted(paid, c.currency),
        )
        by_bill[b.pk].append(fee)
    return by_bill


def fits(line, c):
    amount, tax = Decimal(line["amount"]), Decimal(line["tax"])
    return (
        amount <= Decimal(c["available"])
        and tax <= Decimal(c["included_tax"])
        and Decimal(c["estimate"]) - amount >= Decimal(c["included_tax"]) - tax
    )


def clean(c):
    return {k: v for k, v in c.items() if k not in ("keys", "label", "value", "account")}


def match_note(req, packet):
    doc = checked(packet, req.data.get("document"))
    ws = req.workspace
    check_reference(ws, "AP", doc["vendor"], doc["reference"])
    bills = originals(ws, doc)
    sets = pool(ws, bills)
    learned = match.memory(ws)
    ranked = []
    for row in doc["lines"]:
        b = bills[original_id(doc, row)]
        choices = [c for c in sets[b.pk] if fits(row, c)]
        if not choices:
            raise ValidationError(
                localized(
                    "原账单 {0} 未结余额或可冲减税额不足，请核对原件和已核销金额。", b.reference
                )
            )
        options = match.evaluate(row, doc["vendor"], doc["currency"], choices, learned)
        for o in options:
            o["factors"].insert(0, "original")
            if not row["ref"] and len(choices) == 1 and "item" in o["factors"]:
                o["eligible"] = True
        ranked.append(options)
    suggestions = match.resolve(ranked)
    for row, line in zip(suggestions["rows"], doc["lines"], strict=True):
        row["bill"] = bills[original_id(doc, line)].pk
    edited = service.changed(packet.extracted, doc)
    if "due_on" in edited:
        edited.remove("due_on")
    if [r.get("original") for r in packet.extracted["lines"]] != [
        r["original"] for r in doc["lines"]
    ]:
        edited.append("original")
    result = dict(
        document=doc,
        method=packet.method,
        amended=edited,
        **suggestions,
        originals=[
            dict(
                id=b.pk,
                number=b.number,
                reference=b.reference,
                version=b.version,
                issue_on=str(b.issue_on),
                charges=[clean(c) for c in sets[b.pk]],
            )
            for b in sorted(bills.values(), key=lambda item: item.pk)
        ],
    )
    return dict(
        **result, snapshot=digest((packet.pk, packet.version, packet.checksum, result))
    ), bills


def assignments(plan, rows, bills):
    doc = plan["document"]
    if len(rows) != len(doc["lines"]):
        raise ValidationError("请逐行选择原账单费用。")
    available = {c["id"]: c for b in plan["originals"] for c in b["charges"]}
    saved = []
    totals = {}
    counts = Counter(x["charge"] for x in rows)
    for n, (line, pick, choice) in enumerate(zip(doc["lines"], plan["rows"], rows, strict=True), 1):
        bill = bills[original_id(doc, line)]
        pk = choice["charge"]
        c = available.get(pk)
        if not c or c["bill"] != bill.pk or c["version"] != choice["version"]:
            raise Conflict("所选原账单费用已变化，请重新匹配。")
        chosen = pk == pick["proposed"]
        if (counts[pk] > 1 or not chosen) and not choice["reason"]:
            raise ValidationError(localized("第 {0} 行手工改配或合并，请写明依据。", n))
        total = totals.setdefault(pk, dict(charge=pk, amount=Decimal(0), tax=Decimal(0)))
        for k in ("amount", "tax"):
            total[k] += Decimal(line[k])
        if not fits(total, c):
            raise ValidationError(
                localized("第 {0} 行累计冲减金额、税额或未税金额不在余额范围。", n)
            )
        saved.append(
            dict(
                **choice,
                accepted=chosen,
                **{
                    k: c[k]
                    for k in (
                        "bill",
                        "invoice",
                        "job",
                        "number",
                        "item",
                        "estimate",
                        "paid",
                        "available",
                        "included_tax",
                    )
                },
            )
        )
    return totals, saved


def submit(req, packet):
    form = service.Commit(data=req.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    plan, bills = match_note(req, packet)
    if plan["snapshot"] != data["snapshot"]:
        raise Conflict("原账单、费用或匹配已变化，请重新核对。")
    doc = plan["document"]
    totals, saved = assignments(plan, data["choices"], bills)
    # Reserve the supplier's real external identity once. All parts move states together.
    external = check_reference(req.workspace, "AP", doc["vendor"], doc["reference"])
    group = SupplierCorrection.objects.create(
        workspace=req.workspace,
        source=packet,
        actor=req.member,
        method=packet.method,
        checked=doc,
        proposal=dict(extraction=packet.extracted, matching=plan),
        assignments=saved,
        evidence=data["evidence"],
    )
    for i, b in enumerate(sorted(bills.values(), key=lambda item: item.pk)):
        active = [x.charge for x in b.current_lines if x.charge.state != "void"]
        full = bool(active) and all(
            c.pk in totals and totals[c.pk]["amount"] == c.amount for c in active
        )
        items = [totals[c.pk] for c in active if c.pk in totals]
        payload = dict(
            reference=doc["reference"],
            issued_on=doc["issue_on"],
            kind="reverse" if full else "reduce",
            items=[] if full else items,
            reason=data["evidence"],
            evidence=packet.number,
        )
        entry = credits.propose(
            req,
            b,
            payload=payload,
            note=group,
            identity=digest(("supplier-note-part", external, b.pk)) if i else external,
        )
        if any(
            Decimal(x[k]) != totals[x["charge"]][k]
            for x in entry.lines["items"]
            for k in ("amount", "tax")
        ):
            raise ValidationError("请核对原账单完整冲销时的金额与税额。")
    revise(packet)
    record_event(
        req,
        packet,
        "credit_matched",
        revision=group.pk,
        reference=doc["reference"],
        bills=len(bills),
        manual=sum(not x["accepted"] for x in saved),
        method=packet.method,
    )


def decide(req, packet):
    vote = serializers.ChoiceField(choices=("approve", "reject", "withdraw")).run_validation(
        req.data.get("decision")
    )
    reason = serializers.CharField(max_length=300).run_validation(req.data.get("reason"))
    note = packet.corrections.filter(state="pending").first()
    if not note:
        raise Conflict("当前原件没有待复核的贷项。")
    changes = {e.bill_id: e for e in note.bill_credits.all()}
    if not changes or set(changes) != {x["bill"] for x in note.assignments}:
        raise Conflict("关联的原账单范围有变化。")
    affected = (
        bill_query().filter(workspace=req.workspace, direction="AP", pk__in=changes).order_by("pk")
    )
    if len(affected) != len(changes):
        raise Conflict()
    for b in affected:
        credits.decide(req, b, vote, reason, note_id=note.pk)
    status = {"approve": "approved", "reject": "rejected", "withdraw": "withdrawn"}[vote]
    revise(note, state=status, reviewer=req.member, reason=reason)
    revise(packet)
    record_event(req, packet, "supplier_" + status, revision=note.pk, reason=reason)


def history(packet):
    return [
        dict(
            id=n.pk,
            checked=n.checked,
            state=n.state,
            actor=n.actor.user.username,
            method=n.method,
            amended=n.proposal["matching"]["amended"],
            created_at=n.created_at,
            reviewer=n.reviewer.user.username if n.reviewer else "",
            reason=n.reason,
            evidence=n.evidence,
            items=n.assignments,
            parts=[
                dict(bill=x.bill_id, number=x.number, kind=x.kind, changes=x.lines["items"])
                for x in n.bill_credits.all()
            ],
        )
        for n in packet.corrections.select_related(
            "actor__user", "reviewer__user"
        ).prefetch_related("bill_credits")
    ]
