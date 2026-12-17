# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Join signals with existing decisions and work. Never mutate business data."""

from itertools import chain

from django.utils import timezone

from ..foundation.fingerprints import digest
from ..handover.desk import matters as exchanges
from ..notices.intake import pending as carrier_notices
from ..sales.offers import followups
from ..sales.service import opportunities
from .operations import air, cutovers, desk, documents_and_dates, open_tasks, plans
from .sea import orders as sea_orders
from .settlement import finance
from .signals import Context, select

ISSUE = {
    "mismatch": "issue-conflict",
    "verify": "issue-verify",
    "cutoff": "issue-cutoff",
    "eta": "issue-arrival",
}


def entries(ctx):
    from .ownership import attach

    for row in raw_entries(ctx):
        yield attach(ctx, row)


def raw_entries(ctx):
    by_issue = {}
    for source, row in open_tasks(ctx):
        if (source in ISSUE.values() or source.startswith("issue-air-proof-")) and row.get(
            "shipment"
        ):
            by_issue[(row["shipment"], source)] = row
        else:
            yield row
    pending = {}
    finance_plans = {}
    for row in plans(ctx):
        if row.get("bill"):
            finance_plans.setdefault(
                row["bill"], dict(id=row["id"], number=row["number"], path=row["path"])
            )
        if row["shipment"] or row["enquiry"]:
            pending.setdefault(
                (row["shipment"], row["enquiry"]),
                dict(id=row["id"], number=row["number"], path=row["path"]),
            )
        yield row
    awaiting_proof = set()
    for row in chain(air(ctx), documents_and_dates(ctx, awaiting_proof)):
        if row["kind"] == "air-proof":
            awaiting_proof.add(row["id"])
            source = "issue-" + row["focus"]
        elif row["kind"] in ISSUE:
            source = ISSUE[row["kind"]]
        else:
            yield row
            continue
        if task := by_issue.pop((row["id"], source), None):
            row.update(
                task=dict(
                    id=task["id"],
                    number=task["number"],
                    title=task["title"],
                    path=task["path"],
                    due=task["due"],
                ),
                priority=min(row["priority"], task["priority"]),
                owner=task["owner"],
                mine=task["mine"],
            )
            if (
                not row["due"]
                or task["due"] < row["due"]
                or (task["at"] and task["due"] == row["due"])
            ):
                row.update(due=task["due"], at=task["at"], window=task["window"])
                row.pop("utc_offset", None)
                if offset := task.get("utc_offset"):
                    row["utc_offset"] = offset
            row["refs"].append(task["number"])
            row.pop("proposal", None)
        elif plan := pending.get((row["id"], None)):
            row.pop("proposal", None)
            row["plan"] = plan
        yield row
    yield from by_issue.values()
    for row in desk(ctx):
        if row["kind"] == "mail" and "proposal" in row and (plan := pending.get((None, row["id"]))):
            row.pop("proposal", None)
            row["plan"] = plan
        yield row
    yield from cutovers(ctx)
    yield from opportunities(ctx)
    yield from followups(ctx)
    yield from carrier_notices(ctx)
    yield from sea_orders(ctx)
    for row in finance(ctx):
        if target := (row.get("proposal") or {}).get("bill"):
            if latest := finance_plans.get(target):
                row.pop("proposal")
                row["plan"] = latest
        yield row
    yield from exchanges(ctx)


class WorkSignature:
    """Include each eligible row, independent of the chosen page or iteration order."""

    def __init__(self):
        self.parts = []

    def add(self, row):
        self.parts.append(digest(row))

    def stamp(self, day):
        return digest([day, sorted(self.parts)])


def worklist(req, params, size=30, *, observe=None, at=None, observe_mine=None):
    ctx = Context(req, at if at is not None else timezone.localtime())

    def stream():
        for row in entries(ctx):
            # Personal totals cover all open work, not just the filtered subset.
            if observe_mine and row["mine"]:
                observe_mine(row)
            yield row

    result = select(stream(), params, size, observe=observe)
    result.update(as_of=ctx.now.isoformat(), zone=ctx.ws.time_zone)
    return result
