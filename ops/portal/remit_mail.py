# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Save an internally received payer notice only after review. Bank verification stays separate."""

import hmac
import json
from collections import defaultdict
from decimal import Decimal

from django.core.signing import Signer
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..access import FINANCE, Conflict, next_number, record_event, require
from ..billing.identity import identity, key
from ..billing.snapshot import line_data, totals
from ..billing.views import bill_query
from ..boards.freight import ensure
from ..models import Customer
from ..money import formatted, require_amount
from ..sales.presentation import checksum
from . import advice, invoice_data, matching, remit_source
from .models import AdviceBill, ReceiptAdvice


class Split(s.Serializer):
    reference = s.CharField(max_length=100)
    amount = s.DecimalField(19, 3, min_value=Decimal("0.001"))


class Assessment(advice.Transfer):
    customer = s.CharField(max_length=40, allow_blank=True, required=False, default="")
    items = Split(many=True, allow_empty=False, max_length=remit_source.MAX_ROWS)
    evidence = s.CharField(max_length=300)


def extract(req):
    require(req, FINANCE)
    source, sections = remit_source.collect(req)
    return dict(
        filename=source["filename"], checksum=source["checksum"], **remit_source.read(sections)
    )


def account_bills(ws, items, number):
    owner = None
    if number:
        owner = Customer.objects.filter(workspace=ws, number__iexact=number).first()
        ensure(owner, "未匹配到当前机构的客户编号。")
    refs = {key(x["reference"]) for x in items}
    ensure(len(refs) == len(items), "请合并同一张账单的付款分配。")
    eligible = bill_query().filter(
        workspace=ws, direction="AR", approved_at__isnull=False, state="issued"
    )
    if owner:
        eligible = eligible.filter(party=owner.name)
        by_ref = Q(identity__in=[identity("AR", owner.name, ref) for ref in refs])
    else:
        eligible = eligible.alias(normal=Lower("reference"))
        by_ref = Q(normal__in=refs)
    selected = eligible.filter(Q(number__in=[v.upper() for v in refs]) | by_ref)
    # Bound prefetch even for heavily reused external numbers.
    index = defaultdict(list)
    for b in selected.order_by("pk")[: len(items) + 1]:
        for ref in {key(b.number), key(b.reference)} & refs:
            index[ref].append(b)
    matched = []
    for x in items:
        candidates = index.get(key(x["reference"]), [])
        ensure(candidates, "请核对已开立、无异议的客户应收账单编号。")
        ensure(len(candidates) == 1, "账单编号有多种匹配，请填写客户编号或改用内部编号。")
        b = candidates[0]
        account = invoice_data.customer(b)
        ensure(
            account and (owner is None or owner == account), "请只选择同一客户名下的有效应收账单。"
        )
        owner = account
        matched.append(b)
    ensure(len({b.pk for b in matched}) == len(items), "请合并同一张账单的付款分配。")
    return owner, matched


def differences(suggested, adopted):
    def money(n):
        return Decimal(n) if n else None

    def allocations(v):
        return [(key(i["reference"]), money(i["amount"])) for i in v]

    changes = []
    for name, before in suggested.items():
        after = adopted[name]
        if name == "items":
            same = allocations(before) == allocations(after)
        elif name == "amount":
            same = money(before) == money(after)
        else:
            same = before == after
        if not same:
            changes.append(name)
    return changes


def selection(req):
    raw = req.data.get("selection")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise ValidationError("请核对本次付款分配。") from exc
    ensure(isinstance(raw, dict), "请核对本次付款分配。")
    form = Assessment(data=raw)
    form.is_valid(raise_exception=True)
    return form.validated_data


def prepare(req):
    require(req, FINANCE)
    source, sections = remit_source.collect(req)
    result = remit_source.read(sections)
    data = selection(req)
    day = data["paid_on"]
    code = data["currency"].upper()
    value = require_amount(data["amount"], code)
    splits = data["items"]
    ensure(day <= timezone.localdate(), "付款日不能晚于今天。")
    ensure(sum(x["amount"] for x in splits) == value, "分配合计应等于付款金额。")
    owner, bills = account_bills(req.workspace, splits, data["customer"])
    ident = identity("AR/" + str(owner.pk) + "/" + code, owner.name, data["reference"])
    active = advice.active_for(req.workspace, owner)
    ensure(not active.filter(identity=ident).exists(), "该付款参考已经提交，请联系财务核对。")
    ensure(
        not active.filter(checksum=source["checksum"]).exists(), "该凭据已经提交，请联系财务核对。"
    )

    allocations = []
    by_charge = {}
    expected = {}
    over = False
    for b, split in zip(bills, splits, strict=True):
        ensure(b.currency == code, "请选择同币种、无异议且有效的账单。")
        ensure(b.issue_on <= day, "付款早于开立日，请联系货代核对预款。")
        applied = require_amount(split["amount"], code)
        loaded = [line_data(x, code) for x in b.current_lines]
        total = totals(loaded, code)
        ensure(applied <= Decimal(total["current"]), "指定金额超过账单更正后金额。")
        outstanding = Decimal(total["balance"])
        if applied > outstanding:
            over = True
        expected[b.pk] = applied
        by_charge.update({x.charge_id: b.pk for x in b.current_lines if x.reserved})
        jobs = {v["shipment"]["id"]: v["shipment"]["number"] for v in loaded}
        allocations.append(
            dict(
                bill=b.pk,
                version=b.version,
                edition=b.edition,
                number=b.number,
                reference=b.reference,
                issue_on=str(b.issue_on),
                due_on=str(b.due_on),
                balance=total["balance"],
                current=total["current"],
                amount=formatted(applied, code),
                jobs=[dict(id=pk, number=label) for pk, label in jobs.items()],
                basis=checksum(loaded),
            )
        )
    a = ReceiptAdvice(
        workspace=req.workspace,
        captured_for=owner,
        entered_by=req.member,
        reference=data["reference"],
        paid_on=day,
        currency=code,
        amount=value,
        sender=data["sender"],
        note=data["note"],
        identity=ident,
        **source,
    )
    prior = matching.receipts(a, by_charge, expected)
    ensure(len(prior) <= 50, "相近流水过多，请先从收付流水核对。")
    linkable = any(r["can_link"] for r in prior)
    ensure(not over or linkable, "指定金额超过未核余额，且没有可关联的既有流水。")
    ensure(
        not any(r["same_ref"] for r in prior) or linkable,
        "该付款参考已对应其他收款，请核对原流水。",
    )
    adopted = dict(
        customer=owner.number,
        sender=a.sender,
        reference=a.reference,
        paid_on=str(day),
        currency=code,
        amount=formatted(value, code),
        note=data["note"],
        items=[dict(reference=x["reference"], amount=formatted(x["amount"], code)) for x in splits],
    )
    plan = dict(
        customer=dict(id=owner.pk, number=owner.number, name=owner.name, version=owner.version),
        adopted=adopted,
        entered_customer=data["customer"],
        items=allocations,
        matches=prior,
        changes=differences(result["suggested"], dict(adopted, customer=data["customer"])),
        evidence=data["evidence"],
        source=source["checksum"],
        filename=source["filename"],
        warnings=result["warnings"],
        suggested=result["suggested"],
        marks=result["marks"],
        sections=[entry["name"] for entry in result["sections"]],
        over=over,
    )
    digest = checksum(
        [
            req.workspace.pk,
            req.member.pk,
            req.member.version,
            req.member.role,
            str(timezone.localdate()),
            checksum(result["sections"]),
            plan,
        ]
    )
    return a, plan, digest


def signed(digest):
    return Signer(salt="portfold.remittance.intake").signature(digest)


def preview(req):
    _, plan, digest = prepare(req)
    return dict(plan=plan, signature=signed(digest))


def register(req):
    try:
        notice, plan, digest = prepare(req)
    except ValidationError as exc:
        raise Conflict("付款来件、账单或分配已变化，请重新核对。") from exc
    token = req.data.get("signature")
    checked = req.data.get("checked")
    if (
        (checked is not True and checked != "true")
        or not isinstance(token, str)
        or not token.isascii()
        or not hmac.compare_digest(token, signed(digest))
    ):
        raise Conflict("付款来件、账单或分配已变化，请重新核对。")
    from ..application.inbound import trace

    notice.capture = dict(plan=plan, digest=digest)
    notice.number = next_number(req.workspace, "RN")
    notice.save(force_insert=True)
    trace(req, "remit", notice)
    AdviceBill.objects.bulk_create(
        [
            AdviceBill(
                workspace=req.workspace,
                advice=notice,
                captured_bill_id=x["bill"],
                amount=x["amount"],
                observed=x["balance"],
            )
            for x in plan["items"]
        ]
    )
    record_event(
        req,
        notice,
        "capture_advice",
        amount=notice.amount,
        currency=notice.currency,
        items=len(plan["items"]),
        checksum=notice.checksum,
        digest=digest,
    )
    return dict(id=notice.pk, number=notice.number, version=notice.version, state=notice.state)
