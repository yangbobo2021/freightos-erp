# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Coordinate schematics use the actual plan and never connect to a public map provider."""

from ..boards.forms import pair
from ..boards.freight import amount_text as num
from . import places
from .routing import STOPS


def site(p, kind, at):
    return dict(
        code=p.code,
        name=p.name,
        lat=float(p.lat),
        lon=float(p.lon),
        action=pair(kind),
        time=places.at(p, at),
    )


def chart(ref, rows):
    return dict(title=[ref + " · 站点示意", ref + " · Stop map"], path=rows)


def first(p, at):
    return site(p, "出发|Start", at) | dict(
        reference="", distance="0", load="0", minutes=0, empty=True, state="start"
    )


def preview(v, t):
    points = [first(v.origin, v.start)]
    for x in t.stops:
        p = site(x.site, STOPS[x.kind], x.arrival)
        points.append(
            p
            | dict(
                reference=v.ctx.all[abs(x.code)].reference if x.code else "",
                distance=num(x.edge.km) if x.edge else "0",
                load=num(x.weight),
                minutes=x.drive,
                empty=x.empty,
                state="planned",
            )
        )
    return chart(v.s.number, points)


def overview(run, stops=None):
    points = [first(run.origin, run.start)]
    if stops is None:
        stops = run.stops.select_related("place", "order").order_by("sequence")
    for x in stops:
        if x.state == "void":
            continue
        p = site(x.place, STOPS[x.kind], x.arrival)
        points.append(
            p
            | dict(
                reference=x.order.reference if x.order_id else "",
                distance=num(x.km),
                load=num(x.weight),
                minutes=x.drive,
                empty=bool(x.details.get("empty")),
                state=x.state,
                arrived=places.at(x.place, x.arrived) if x.arrived else "",
            )
        )
    return chart(run.number, points)
