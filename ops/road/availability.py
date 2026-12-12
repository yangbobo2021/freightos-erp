# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resource gates are shared by advisory search, reservation and the final dispatch."""

from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Q

from ..boards.freight import ensure
from . import common as c
from .models import Fleet, FleetLicence, FleetService, RoadAsset, RoadDriver


@dataclass(frozen=True)
class Result:
    resource: str
    kind: str
    passed: bool
    reason: str
    evidence: tuple = ()


def holder(x):
    if isinstance(x, RoadDriver):
        return ("driver", x.pk)
    if isinstance(x, RoadAsset):
        return ("asset", x.pk)
    return ("fleet", x.pk)


def identity(x):
    return x.code + " · " + (x.registration if isinstance(x, RoadAsset) else x.name)


def compatible(power, towed):
    if power.kind not in c.POWER:
        return False
    if power.kind != "tractor":
        return not towed
    return bool(
        towed and towed.kind in c.TOW and power.coupling and power.coupling == towed.coupling
    )


def conflicts(q, start, end):
    return q.filter(
        Q(state__in=["open", "review"]) | Q(state="planned", start__lt=end, end__gt=start)
    )


def free(asset, start, end):
    return not conflicts(asset.services.all(), start, end).exists()


def require_all(results):
    failed = [r.resource + " · " + r.reason.split("|")[0] for r in results if not r.passed]
    if failed:
        ensure(False, "；".join(failed[:12]))


class Checks:
    def __init__(self, ws, start, end, fleets=None):
        ensure(
            start < end and end - start <= timedelta(days=370),
            "请核对前后时刻，查询区间最长 370 天。",
        )
        self.start = start
        self.end = end
        docs = FleetLicence.objects.filter(
            workspace=ws,
            state="active",
            start__lte=start.date() + timedelta(days=2),
            end__gte=end.date() - timedelta(days=2),
        )
        jobs = conflicts(FleetService.objects.filter(workspace=ws), start, end)
        if fleets is not None:
            docs = docs.filter(fleet_id__in=fleets)
            jobs = jobs.filter(asset__fleet_id__in=fleets)
        self.service = {}
        self.docs = {}
        for job in jobs:
            self.service.setdefault(job.asset_id, []).append(job.number)
        for doc in docs.order_by("-end", "number"):
            self.docs.setdefault((doc.fleet_id, doc.driver_id, doc.asset_id, doc.kind), []).append(
                doc
            )

    def dates(self, fleet):
        return c.local(fleet, self.start), c.local(fleet, self.end - timedelta(microseconds=1))

    def check(self, x, *, countries, categories=(), power=None, km=0):
        fleet = c.subject(x)
        resource = identity(x)

        def result(kind, ok, yes, no, refs=()):
            return Result(resource, kind, bool(ok), yes if ok else no, tuple(refs))

        active = bool(
            x.state == "active"
            and fleet.state == "active"
            and (not fleet.partner_id or fleet.partner.active)
        )
        yield result(
            "status",
            active,
            "资料有效|Profile active",
            "车队、外协单位或资源暂停|Fleet, partner or resource suspended",
        )
        first, last = self.dates(fleet)
        if isinstance(x, Fleet):
            kinds = ["operator", "insurance"] if x.insurance else ["operator"]
        elif isinstance(x, RoadDriver):
            kinds = ["driver"]
        else:
            kinds = ["asset"]
            yield result(
                "inspection",
                x.inspect_by >= last,
                "检期覆盖|Inspection current",
                "超出复检日期|Inspection due",
            )
            yield result(
                "mileage",
                x.service_km is None or x.km + km < x.service_km,
                "未触及保养里程|Within maintenance mileage",
                "触及保养里程|Service mileage reached",
            )
            jobs = self.service.get(x.pk, [])
            yield result(
                "service",
                not jobs,
                "无重叠检修|No service conflict",
                "检修、待验收或故障停用|Maintenance or unresolved defect",
                jobs,
            )
        areas = sorted(set(countries))
        ensure(areas, "至少选择一个经营地区。")
        goods = sorted(set(categories)) or [None]
        for kind in kinds:
            chosen = []
            missing = set()
            docs = self.docs.get(
                (
                    fleet.pk,
                    x.pk if kind == "driver" else None,
                    x.pk if kind == "asset" else None,
                    kind,
                ),
                [],
            )
            eligible = [
                doc
                for doc in docs
                if doc.start <= first
                and doc.end >= last
                and (not power or kind != "driver" or power in doc.types)
            ]
            for region in areas:
                for category in goods:
                    match = next(
                        (
                            doc
                            for doc in eligible
                            if region in doc.countries
                            and (not category or category in doc.categories)
                        ),
                        None,
                    )
                    if match:
                        if match.number not in chosen:
                            chosen.append(match.number)
                    else:
                        missing.add(region + ((" · " + category) if category else ""))
            phrase = ", ".join(sorted(missing)[:12])
            cn, en = c.PAPERS[kind].split("|")
            yield result(
                kind,
                not missing,
                cn + "有效|" + en + " in force",
                cn + "未覆盖 " + phrase + "|" + en + " missing for " + phrase,
                chosen,
            )


def checks_for(ws, r, d):
    fleet = c.subject(r)
    engine = Checks(ws, d["start"], d["end"], [fleet.pk])
    opts = dict(
        countries=c.unique(d["countries"], "country"),
        categories=c.unique(d["categories"], "category"),
        power=d.get("power"),
        km=d.get("km", 0),
    )
    rows = list(engine.check(fleet, **opts))
    if r != fleet:
        rows.extend(engine.check(r, **opts))
    return rows
