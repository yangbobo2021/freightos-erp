# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare one bill against its reserved estimates with all other job lines held fixed."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, require
from ..foundation.fingerprints import digest
from ..metrics.charges import billed_lines
from ..metrics.outcome import Native, report
from ..metrics.profit import job_values
from ..metrics.valuation import REVIEW
from ..models import Charge, Shipment, Stage
from ..money import formatted
from ..opening.dates import opened
from .models import BillProjection
from .service import group, verify_draft

ZERO = Decimal(0)


def amounts(data, code):
    return {key: formatted(n or ZERO, code) for key, n in data.items()}


def sources(link):
    result = defaultdict(list)
    if link:
        for index, assignment in enumerate(link.assignments, 1):
            split = assignment.get("allocation")
            for part in split["parts"] if split else [assignment]:
                result[part["charge"]].append(index)
    return result


def dataset(b, records):
    jobs = defaultdict(list)
    for r in records:
        c = r.charge
        if (
            not r.reserved
            or c.workspace_id != b.workspace_id
            or c.pass_through
            or group(c) != group(b)
            or not c.shipment_id
            or c.shipment_id != r.shipment.get("id")
            or c.shipment.workspace_id != b.workspace_id
            or c.shipment.stage == Stage.CANCELLED
        ):
            raise Conflict()
        jobs[c.shipment_id].append(r)
    days = dict(
        Shipment.objects.filter(workspace_id=b.workspace_id, pk__in=jobs)
        .annotate(opened=opened())
        .values_list("id", "opened")
    )
    if not jobs or days.keys() != jobs.keys():
        raise Conflict()
    all_costs = Charge.objects.filter(
        workspace_id=b.workspace_id,
        shipment_id__in=jobs,
        pass_through=False,
        opening_balance__isnull=True,
    ).exclude(state="void")
    native, other, current = defaultdict(list), defaultdict(set), {}
    for c, tax, _ in billed_lines(all_costs):
        if c.currency == b.currency:
            native[c.shipment_id].append((c, tax))
            if c.bill_id == b.pk:
                current[c.pk] = (c, tax)
        else:
            other[c.shipment_id].add(c.currency)
    for pk, rows in jobs.items():
        yield rows, days[pk], native[pk], sorted(other[pk]), current


def effective(r, current, posted):
    if posted and r.charge.state == "void":
        # A fully credited charge retains its old amount for history.
        return ZERO, ZERO, None
    if r.charge_id not in current:
        raise Conflict()
    charge, tax = current[r.charge_id]
    if posted:
        if charge.state not in ("paid", "invoiced") or charge.amount > r.amount or tax > r.tax:
            raise Conflict()
        return charge.amount, tax, None
    return r.amount, r.tax, charge.accrued


def compare(b, records):
    link = getattr(b, "supplier_link", None)
    imported = sources(link)
    code = b.currency
    posted = bool(b.approved_at)
    money = Native(code)
    sign = 1 if b.direction == "AR" else -1
    metrics = defaultdict(lambda: ZERO)
    jobs = []
    currencies = set()
    for rows, day, native, other, current in dataset(b, records):
        job = rows[0].charge.shipment
        lines = []
        v = defaultdict(lambda: ZERO)
        for r in rows:
            gross, tax, accrued = effective(r, current, posted)
            net = gross - tax
            changes = dict(
                original_gross=r.amount,
                credit=r.amount - gross,
                estimate=r.estimate,
                gross=gross,
                tax=tax,
                net=net,
                gross_delta=gross - r.estimate,
                net_delta=net - r.estimate,
                impact=sign * (net - r.estimate),
            )
            for key, amount in changes.items():
                v[key] += amount
            lines.append(
                dict(
                    sequence=r.sequence,
                    charge=r.charge_id,
                    number=r.charge.number,
                    item=r.item,
                    accrued=accrued,
                    sources=imported[r.charge_id],
                    **amounts(changes, code),
                )
            )
        live = job_values(native, None, money)
        v["baseline"] = live["profit"] - (v["impact"] if posted else ZERO)
        v["after"] = v["baseline"] + v["impact"]
        for side, key in (("AR", "revenue"), ("AP", "cost")):
            v[key] = live[key] + (v["net_delta"] if not posted and b.direction == side else ZERO)
        if v["revenue"] - v["cost"] != v["after"]:
            raise Conflict()
        for key, amount in v.items():
            metrics[key] += amount
        currencies.update(other)
        jobs.append(
            dict(
                id=job.pk,
                number=job.number,
                customer=job.customer_name,
                house=job.hbl,
                master=job.consol.mbl if job.consol_id else "",
                other_currencies=other,
                turns_negative=not other and v["baseline"] >= 0 and v["after"] < 0,
                report=report("profit", day, day, currency=code, f_job=job.pk) if native else "",
                lines=lines,
                **amounts(v, code),
            )
        )
    jobs.sort(key=lambda row: (Decimal(row["impact"]), row["number"]))
    return dict(
        bill=b.pk,
        number=b.number,
        version=b.version,
        edition=b.edition,
        posted=posted,
        direction=b.direction,
        currency=code,
        source=link.source_id if link else None,
        pending_credit=b.state == "adjusting",
        totals=amounts(metrics, code),
        jobs=jobs,
        other_currencies=sorted(currencies),
        declines=sum(Decimal(j["impact"]) < 0 for j in jobs),
        turns_negative=sum(j["turns_negative"] for j in jobs),
    )


def assess(req, b):
    require(req, REVIEW)
    if b.state in ("cancelled", "void"):
        raise ValidationError("已撤销或整单冲销，请改查有效账单。")
    if not b.approved_at:
        verify_draft(b, b.current_lines)
    result = compare(b, b.current_lines)
    original = None
    if b.approved_at and (projection := getattr(b, "projection", None)):
        old = projection.compared
        if (
            projection.workspace_id != req.workspace.pk
            or old.get("bill") != b.pk
            or old.get("edition") != b.edition
            or old.get("currency") != b.currency
            or digest(old) != projection.digest
        ):
            raise Conflict("入账时的毛利测算记录不一致，请联系管理员。")
        original = dict(
            confirmed=projection.confirmed,
            at=b.approved_at.isoformat(),
            totals=old["totals"],
            jobs=old["jobs"],
        )
    return dict(result, proof=digest(result), as_of=timezone.now().isoformat(), original=original)


def capture(req, b, records):
    # Posting runs inside the same workspace transaction as all changes to costs.
    compared = compare(b, records)
    key = digest(compared)
    confirmed = "comparison" in req.data
    if confirmed and req.data.get("comparison") != key:
        raise Conflict("毛利测算依据有变化，请刷新账单后重新核对。")
    return BillProjection.objects.create(
        workspace=req.workspace, bill=b, compared=compared, digest=key, confirmed=confirmed
    )
