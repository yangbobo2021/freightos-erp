# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve only the source references observed in this workspace. No fuzzy ID substitution."""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta

from django.db.models import Q
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..air.common import ACTIVE
from ..air.models import Flight, Hop
from ..models import Consol, Shipment, Stage
from ..sea.models import LIVE, Booking, SeaUnit
from .timing import as_air, station_time

MAX_ROWS = 240
MAX_HITS = 30
IDENTIFIERS = frozenset(("master", "house", "booking", "unit", "flight"))
AIR = ("cutoff", "depart", "arrive")
OCEAN = ("cutoff", "etd", "eta", "vessel", "voyage")


class Search(serializers.Serializer):
    hint = serializers.CharField(required=False, allow_blank=True, max_length=100, default="")
    service_on = serializers.DateField(required=False, allow_null=True, default=None)

    def validate_service_on(self, value):
        if value and not date(1900, 1, 1) <= value <= date(2199, 12, 31):
            raise ValidationError("请核对原班次出发日。")
        return value


def filters(data):
    s = Search(data=data)
    s.is_valid(raise_exception=True)
    return s.validated_data


def fields(mode):
    return AIR if mode == "air" else OCEAN


def plan(mode, target):
    if mode == "air":
        return {
            k: station_time(
                getattr(target, k), target.destination if k == "arrive" else target.origin
            )
            for k in AIR
        }
    return {k: str(getattr(target, k) or "") for k in OCEAN}


def by(values, *keys):
    result = Q(pk__in=[])
    for v in values:
        for key in keys:
            result |= Q(**{key + "__iexact": v})
    return result


def air_identifiers(ws, source, refs):
    hops = Hop.objects.filter(
        workspace=ws,
        active=True,
        booking__workspace=ws,
        booking__state__in=ACTIVE,
        booking__file__workspace=ws,
        booking__file__consol__workspace=ws,
    ).exclude(booking__file__state="cancelled")
    queries = {
        "master": ("booking__file__waybill__code", "booking__file__consol__mbl"),
        "house": ("booking__loads__house__label", "booking__loads__house__shipment__hbl"),
        "booking": ("booking__request_ref", "booking__number", "booking__confirmation"),
    }
    for key, text in refs.items():
        if key == "flight":
            yield key, source.filter(by(text, "code"))
        if key in queries:
            ids = hops.filter(by(text, *queries[key])).values("flight_id")
            yield key, source.filter(pk__in=ids)
        if key == "hint":
            ids = hops.filter(
                by(
                    text,
                    *sum(queries.values(), ()),
                    "booking__file__number",
                    "booking__file__consol__number",
                )
            ).values("flight_id")
            yield key, source.filter(by(text, "code", "number") | Q(pk__in=ids))


def sea_identifiers(ws, source, refs):
    jobs = Shipment.objects.filter(workspace=ws).exclude(stage=Stage.CANCELLED)
    bookings = Booking.objects.filter(workspace=ws, state__in=LIVE)
    units = SeaUnit.objects.filter(workspace=ws, booking__workspace=ws, booking__state__in=LIVE)
    for key, text in refs.items():
        query = Q(pk__in=[])
        if key == "hint":
            query |= by(text, "number", "mbl", "voyage", "vessel")
        if key in ("voyage", "vessel", "master"):
            query |= by(text, "mbl" if key == "master" else key)
        if key in ("house", "hint"):
            query |= Q(pk__in=jobs.filter(by(text, "hbl")).values("consol_id"))
        if key in ("booking", "hint"):
            query |= Q(pk__in=jobs.filter(by(text, "booking")).values("consol_id"))
            query |= Q(
                pk__in=bookings.filter(by(text, "carrier_ref", "number", "service_ref")).values(
                    "consol_id"
                )
            )
        if key in ("unit", "hint"):
            query |= Q(pk__in=units.filter(by(text, "code")).values("booking__consol_id"))
        yield key, source.filter(query)


def options(item, facts, search):
    ws, air = item.workspace_id, item.mode == "air"
    refs = defaultdict(set)
    for r in facts["refs"]:
        if not r["replacement"]:
            refs[r["key"]].add(r["value"])
    lanes = refs.pop("route", set())
    if search["hint"]:
        refs["hint"].add(search["hint"])
    if sum(map(len, refs.values())) > MAX_HITS or "many" in facts["warnings"]:
        return dict(results=[], count=0, limited=True, unmatched=[], multiple=[], overflow=True)
    if air:
        source = Flight.objects.filter(workspace=ws)
        changed = set(item.actions.values_list("flight_id", flat=True))
        date_key = "depart"
    else:
        source = Consol.objects.filter(
            Q(mode="ocean") | Q(mode="multimodal", sea_bookings__state__in=LIVE), workspace=ws
        ).distinct()
        changed = set(item.actions.values_list("consol_id", flat=True))
        date_key = "etd"
    day = search["service_on"]
    if day and air:
        midnight = datetime.combine(day, time.min, tzinfo=UTC)
        source = source.filter(
            depart__gte=midnight - timedelta(days=1), depart__lt=midnight + timedelta(days=2)
        )
    elif day:
        source = source.filter(etd=day)
    searcher = air_identifiers if air else sea_identifiers
    matches = defaultdict(set)
    excess = set()
    found = set()
    for key, query in searcher(ws, source, refs):
        # Each reference class has an independent bound. Do not expand a
        # voyage or recurring flight into an unbounded list of occurrences.
        ids = list(
            query.order_by("-" + date_key, "id").values_list("pk", flat=True)[: MAX_ROWS + 1]
        )
        if ids:
            found.add(key)
        if len(ids) > MAX_ROWS:
            excess.add(key)
        for pk in ids[:MAX_ROWS]:
            matches[pk].add(key)
    if search["hint"]:
        matches = {pk: keys for pk, keys in matches.items() if "hint" in keys}
    limited = bool(excess)
    out = []
    expected = set(refs)
    for r in source.filter(pk__in=matches).order_by("pk"):
        before = plan(item.mode, r)
        if day and before[date_key][:10] != str(day):
            continue
        matched = matches[r.pk].copy()
        # A broad reference can be truncated before an exact master match.
        if "flight" in excess and r.code.upper() in refs["flight"]:
            matched.add("flight")
        if "vessel" in excess and r.vessel.upper() in refs["vessel"]:
            matched.add("vessel")
        if "voyage" in excess and r.voyage.upper() in refs["voyage"]:
            matched.add("voyage")
        difference = expected - matched
        if lanes:
            if r.origin[-3:] + "-" + r.destination[-3:] in lanes:
                matched.add("route")
            else:
                difference.add("route")
        for key in fields(item.mode):
            old = [f for f in facts["fields"] if f["key"] == key and f["old"] and f.get("day")]
            if not old:
                continue

            def agrees(f, key=key, r=r, before=before):
                if air and not f["problem"]:
                    return as_air(f, r).get("value") == before[key]
                return f["day"] == before[key][:10]

            if any(agrees(f) for f in old):
                matched.add("old_" + key)
            else:
                difference.add("old_" + key)
        blocked = bool(
            (IDENTIFIERS & difference) or r.pk in changed or (air and r.state != "scheduled")
        )
        # No percentages. Expose exact agreements and contradictions to the operator.
        out.append(
            dict(
                id=r.pk,
                version=r.version,
                number=r.number,
                carrier=r.carrier,
                origin=r.origin,
                destination=r.destination,
                service=r.code if air else r.vessel + " · " + r.voyage,
                name=r.number if air else r.mbl,
                plan=before,
                match=sorted(matched),
                conflict=sorted(difference),
                disabled=blocked,
                applied=r.pk in changed,
                state=r.state if air else "",
                to=f"/work/flights/{r.pk}" if air else f"/consols/{r.pk}",
            )
        )
    out.sort(
        key=lambda x: (
            x["disabled"],
            len(x["conflict"]),
            -len(x["match"]),
            x["plan"][date_key],
            x["id"],
        )
    )
    return dict(
        results=out[:MAX_HITS],
        count=len(out),
        limited=limited or len(out) > MAX_HITS,
        unmatched=sorted(expected - found),
        multiple=sorted(k for k, v in refs.items() if len(v) > 1),
        overflow=False,
    )
