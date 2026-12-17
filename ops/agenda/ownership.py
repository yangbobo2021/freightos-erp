# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bind every visible reminder, after merging duplicates, to one accountable member."""

from datetime import datetime

from django.utils import timezone

from ..foundation.roles import LEADS, SALES
from .signals import repeated_offset

SOURCES = {
    "task": "task",
    "mail": "enquiry",
    "opportunity": "opportunity",
    "approval": "quote",
    "reprice": "quote",
    "quote_follow": "quote",
    "mismatch": "shipment",
    "verify": "shipment",
    "eta": "shipment",
    "cutoff": "shipment",
    "air_target": "shipment",
    "air-proof": "shipment",
    "air": "airbooking",
    "sea_order": "oceanbill",
    "carrier-notice": "carriernotice",
    "plan": "brief",
    "shipment-import": "openingbatch",
    "balance-import": "openingbatch",
    "balance-return": "openingreturn",
    "period": "periodreview",
    "bill": "freightbill",
    "credit": "billcredit",
    "supplier": "supplierpacket",
    "supplier_credit": "suppliercorrection",
    "funds": "fundsorder",
    "limit": "creditcontrol",
    "accrual": "costaccrual",
    "receipt_advice": "receiptadvice",
    "statement_issue": "statementdelivery",
    "bill_dispute": "freightbill",
    "overdue": "charge",
    "collection": "charge",
    "basis-review": "feebasis",
    "feecheck": "shipment",
    "transfer-review": "officetransfer",
    "transfer-arrival": "officetransfer",
    "transfer-return": "officetransfer",
    "transfer-file": "officetransfer",
    "transfer-receipt": "officetransfer",
    "transfer-progress": "officetransfer",
}


def attach(ctx, row):
    kind = row["kind"]
    key = SOURCES[kind]
    target = row.pop("_duty_target", row["id"])
    if task := row.get("task"):
        key, target = "task", task["id"]
    elif kind == "overdue" and row["path"].startswith("/bills/"):
        key = "freightbill"
    elif kind == "collection" and row["owner"]:
        # The collector has a party-level mandate, separate from the invoice.
        key = "collection"
    elif kind == "feecheck":
        key = "fees"
    info = ctx.book.summary(key, target, assigned=row["owner"])
    if kind == "plan" and row["owner"] and row["owner"] != info["member"]:
        # Current source permissions supersede a previously captured referral.
        info = ctx.book.fallback(key, target, assigned=row["owner"])
    if (
        info["member"] != ctx.req.member.pk
        and ctx.role not in LEADS
        and (not info["pending"] or info["pending"]["recipient"] != ctx.req.member.pk)
    ):
        info = dict(info, to="", pending=None)
    if kind == "mail" and ctx.role not in SALES:
        info = dict(
            info,
            due=info["dispatch_by"],
            late=bool(info["dispatch_by"] and ctx.instant > info["dispatch_by"]),
            pending=None,
            to="",
            escalation=None,
        )
    row.update(
        assignee=row["owner"],
        owner=info["member"],
        mine=info["member"] == ctx.req.member.pk
        or bool(info["pending"] and info["pending"]["recipient"] == ctx.req.member.pk),
        responsibility=info,
    )
    # Keep source dates and route deadlines separate. A timed dispatch that
    # comes first must be actionable today even if the original has no SLA.
    due = info["dispatch_by"]
    if info["pending"]:
        reply = info["pending"]["respond_by"]
        due = min(due, reply) if due else reply
    if due:
        local = timezone.localtime(due, ctx.now.tzinfo)
        if (
            not row["due"]
            or (
                row["at"] and datetime.fromisoformat(row["at"]) > due and row["due"] == local.date()
            )
            or row["due"] > local.date()
        ):
            late = ctx.instant > due
            row.update(
                due=local.date(),
                at=local.isoformat(),
                window="late" if late else "today" if local.date() == ctx.today else "future",
            )
            row.pop("utc_offset", None)
            if offset := repeated_offset(local):
                row["utc_offset"] = offset
        if ctx.instant > due:
            row.update(priority=0, review=row["review"] or ctx.role in LEADS)
    return row
