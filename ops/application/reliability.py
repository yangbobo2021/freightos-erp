# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One historical observation per carrier service, shared by contracts and pricing."""

import unicodedata
from datetime import timedelta
from decimal import Decimal

from django.db.models import OuterRef, Subquery
from django.utils import timezone

from ..air.timetable import plan_day
from ..models import Milestone, Stage


def departure(mode, etd, vessel, voyage):
    """One scheduled service may carry multiple masters and many houses."""

    def normalized(value):
        return "".join(unicodedata.normalize("NFKC", value).casefold().split())

    return (etd, normalized(voyage), "" if mode == "air" else normalized(vessel))


def reliability(workspace, fields, carriers, *, current=None):
    """Equal weight per scheduled service, not per event, house or master."""
    today = timezone.localdate()
    mode = fields["mode"]
    skip = departure(mode, current.etd, current.vessel, current.voyage) if current else None
    # Match the service report's first actual arrival per job, including the date
    # boundary. A later duplicate may not bring an old arrival back into scope.
    first = Milestone.objects.filter(
        workspace=workspace, stage=Stage.ARRIVED, shipment_id=OuterRef("shipment_id")
    ).order_by("occurred_on", "pk")
    reports = (
        Milestone.objects.filter(
            workspace=workspace,
            pk=Subquery(first.values("pk")[:1]),
            stage=Stage.ARRIVED,
            occurred_on__range=(today - timedelta(days=364), today),
            shipment__mode=mode,
            shipment__origin=fields["origin"],
            shipment__destination=fields["destination"],
            shipment__consol__carrier__in=carriers,
        )
        .exclude(shipment__stage=Stage.CANCELLED)
        .annotate(effective_eta=plan_day("eta", "shipment__"))
        .order_by("-occurred_on", "-id")
        .values(
            "shipment_id",
            "shipment__number",
            "shipment__consol__carrier",
            "shipment__consol__etd",
            "shipment__consol__vessel",
            "shipment__consol__voyage",
            "effective_eta",
            "occurred_on",
        )
    )
    trips = {name: {} for name in carriers}
    for r in reports.iterator():
        if r["effective_eta"] is None:
            continue
        key = departure(
            mode,
            r["shipment__consol__etd"],
            r["shipment__consol__vessel"],
            r["shipment__consol__voyage"],
        )
        if key == skip:
            continue
        grouped = trips[r["shipment__consol__carrier"]]
        trip = grouped.setdefault(key, {"n": 0, "late": 0})
        gap = (r["occurred_on"] - r["effective_eta"]).days
        trip["n"] += 1
        trip["late"] += int(gap > 0)
        # Link to the largest delay in each recent service, keeping the counts visible.
        if "days" not in trip or gap > trip["days"]:
            trip.update(id=r["shipment_id"], number=r["shipment__number"], days=gap)
    samples = {}
    for name, grouped in trips.items():
        groups = list(grouped.values())
        runs = len(groups)
        weighted = sum(Decimal(g["late"]) / g["n"] for g in groups)
        samples[name] = dict(
            n=sum(g["n"] for g in groups),
            late=sum(g["late"] for g in groups),
            runs=runs,
            weighted_late=float(round(weighted, 6)),
            risk=float(round(100 * (weighted + 1) / (runs + 2), 1)) if runs >= 5 else None,
            examples=groups[:4],
        )
    return samples
