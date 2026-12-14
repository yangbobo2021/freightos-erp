# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read open receivables in deterministic groups without silently dropping late pages."""

import hashlib
import json
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import batched, groupby

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..charge_sources import origin, with_sources
from ..directory.models import DirectorySite
from ..directory.references import address, party
from ..models import Charge, Customer, Stage
from ..money import digits, formatted
from ..movement import Direction, Mode
from . import lock
from .snapshot import office_of, references

PAGE = 10
LINES = 100
MAX_PAGE_LINES = 500
MAX_CHARGE = 2**63 - 1
MILESTONES = {
    "departed": (Stage.DEPARTED, Stage.ARRIVED, Stage.RELEASED, Stage.DELIVERED),
    "arrived": (Stage.ARRIVED, Stage.RELEASED, Stage.DELIVERED),
    "delivered": (Stage.DELIVERED,),
}


class Scope(serializers.Serializer):
    cutoff = serializers.DateField(required=False)
    issue_on = serializers.DateField(required=False)
    mode = serializers.ChoiceField(choices=("", *Mode.values), default="")
    direction = serializers.ChoiceField(choices=("", *Direction.values), default="")
    milestone = serializers.ChoiceField(choices=("", *MILESTONES), default="")
    grouping = serializers.ChoiceField(choices=("account", "job"), default="account")
    currency = serializers.CharField(max_length=3, min_length=3, allow_blank=True, default="")
    party = serializers.CharField(max_length=160, allow_blank=True, default="")
    page = serializers.IntegerField(min_value=1, max_value=1000000, default=1)

    def validate_currency(self, value):
        if value:
            digits(value.upper())
        return value.upper()

    def validate(self, data):
        today = timezone.localdate()
        issue = data.setdefault("issue_on", today)
        cutoff = data.setdefault("cutoff", issue)
        if not date(1900, 1, 1) <= cutoff <= issue <= today:
            raise ValidationError(
                "请核对预估截止日和制单日，截止日不得晚于制单日，两者都不得晚于今天。"
            )
        return data


def signature(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def visible(ws, criteria):
    before = timezone.make_aware(datetime.combine(criteria["cutoff"] + timedelta(days=1), time.min))
    q = (
        Charge.objects.filter(
            workspace=ws,
            shipment__workspace=ws,
            direction="AR",
            state="estimated",
            created_at__lt=before,
            pass_through=False,
        )
        .exclude(shipment__stage__in=(Stage.CANCELLED, Stage.CLOSED))
        .exclude(bill_lines__reserved=True)
    )
    if mode := criteria["mode"]:
        q = q.filter(shipment__mode=mode)
    if direction := criteria["direction"]:
        q = q.filter(shipment__direction=direction)
    if mark := criteria["milestone"]:
        q = q.filter(shipment__stage__in=MILESTONES[mark])
    if currency := criteria["currency"]:
        q = q.filter(currency=currency)
    if choice := criteria["party"]:
        q = q.filter(party__icontains=choice)
    return q.order_by("party", "currency", "shipment_id", "pk")


def partition(q, criteria):
    """A company/currency group may occupy several statement-sized slices."""
    account = criteria["grouping"] == "account"
    part = 1
    lines = sets = prior = 0
    selected = []
    requested = criteria["page"]
    fields = ("party", "currency", "shipment_id", "id")
    stream = q.values_list(*fields).iterator(chunk_size=1000)
    size = 2 if account else 3
    for _, items in groupby(stream, key=lambda row: row[:size]):
        for block in batched(items, LINES):
            if sets == PAGE or lines + len(block) > MAX_PAGE_LINES:
                prior += lines
                lines = sets = 0
                part += 1
            if part == requested:
                selected.extend(r[-1] for r in block)
            lines += len(block)
            sets += 1
    return selected, part, prior + lines


def directory(ws, charges):
    names = {c.party for c in charges}
    customers = {r.name: r for r in Customer.objects.filter(workspace=ws, name__in=names)}
    offices = {s["id"] for c in charges if (s := c.directory.get("party", {}).get("site"))}
    sites = DirectorySite.objects.filter(workspace=ws).in_bulk(offices)
    return customers, sites


def resolve(c, customers, sites):
    if c.service_customer_id or origin(c):
        return "source", None
    return account_for(c, customers, sites)


def account_for(c, customers, sites):
    snap = c.directory.get("party")
    company = customers.get(c.party)
    if not company:
        return "unlisted", None
    if not company.active:
        return "inactive", None
    if snap:
        if snap["id"] != company.pk or snap["name"] != company.name:
            return "identity", None
    elif c.shipment.customer_id != company.pk:
        return "unlinked", None
    site = None
    if snap and (point := snap.get("site")):
        site = sites.get(point["id"])
        if not site or not site.active or site.party_id != company.pk:
            return "site", None
        if "invoice" not in site.uses:
            return "purpose", None
    current = party(company, site)
    place = address(current)
    if len(place) > 400:
        return "length", None
    if snap and (
        snap["terms_days"] != company.terms_days
        or address(snap) != place
        or any(
            snap.get(field) != current.get(field) for field in ("registration", "country", "number")
        )
    ):
        return "terms", None
    return "", dict(
        customer=company.pk,
        code=company.number,
        version=company.version,
        party=company.name,
        address=place,
        registration=company.registration,
        country=company.country,
        days=company.terms_days,
        site=site.pk if site else None,
        site_label=site.label if site else "",
        site_version=site.version if site else None,
    )


def ensure_account(req, bill, records):
    """An edited bill still belongs to the same identified customer and site as its run."""
    original = next((d for d in bill.run.snapshot["original"] if d["id"] == bill.pk), None)
    if not original:
        raise Conflict()
    charges = [record.charge for record in records]
    customers, sites = directory(req.workspace, charges)
    for charge in charges:
        reason, resolved = account_for(charge, customers, sites)
        if reason or any(
            resolved[k] != original[k]
            for k in (
                "customer",
                "code",
                "party",
                "registration",
                "country",
                "site",
                "address",
                "days",
            )
        ):
            raise Conflict("当前往来档案、地址或账期与批次不符，请撤销该账单后重新核对制单。")


def amount_rows(charges):
    groups = Counter()
    for c in charges:
        groups[c.currency] += c.amount
    return [{"currency": cur, "amount": formatted(n, cur)} for cur, n in sorted(groups.items())]


def gather(req, criteria):
    ws = req.workspace
    lock.check(req, criteria["issue_on"])
    q = visible(ws, criteria)
    ids, pages, total = partition(q, criteria)
    return assemble(req, criteria, q, ids, pages, total)


def assemble(req, criteria, q, ids, pages, total):
    """Resolve a page or a bounded selection from a verified reporting cohort."""
    ws = req.workspace
    today = timezone.localdate()
    issue = criteria["issue_on"]
    charges = (
        list(with_sources(q.filter(pk__in=ids), ws).select_related("shipment__consol"))
        if ids
        else []
    )
    customers, sites = directory(ws, charges)
    work = {}
    blocked = []
    for c in charges:
        row = dict(
            id=c.pk,
            number=c.number,
            version=c.version,
            amount=formatted(c.amount, c.currency),
            item=c.item,
            shipment=references(c.shipment),
            shipment_version=c.shipment.version,
            stage=c.shipment.stage,
            created_on=str(timezone.localdate(c.created_at)),
        )
        reason, account = resolve(c, customers, sites)
        if reason:
            blocked.append(
                dict(**row, party=c.party, currency=c.currency, reason=reason, source=origin(c))
            )
            continue
        key = (
            account["customer"],
            account["site"],
            c.currency,
            c.shipment_id if criteria["grouping"] == "job" else 0,
        )
        work.setdefault(key, []).append((account, row))
    docs = []
    for (_, _, currency, _), members in work.items():
        for group in batched(members, LINES):
            account = group[0][0]
            rows = [r[1] for r in group]
            gross = sum(Decimal(v["amount"]) for v in rows)
            docs.append(
                dict(
                    key=rows[0]["id"],
                    **account,
                    currency=currency,
                    amount=formatted(gross, currency),
                    due_on=str(issue + timedelta(days=account["days"])),
                    rows=rows,
                )
            )
    scope = {**criteria, "issue_on": str(issue), "cutoff": str(criteria["cutoff"])}
    result = dict(
        workspace=ws.pk,
        office=office_of(ws),
        office_version=ws.version,
        zone=ws.time_zone,
        actor=req.member.pk,
        actor_version=req.member.version,
        day=str(today),
        scope=scope,
        count=total,
        pages=pages,
        lines=len(ids),
        totals=amount_rows(charges),
        blocked=blocked,
        documents=docs,
    )
    # The digest binds the reviewed page, even where the customer has several invoice addresses.
    result["token"] = signature(result)
    return result
