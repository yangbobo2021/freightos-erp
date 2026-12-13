# SPDX-FileCopyrightText: 2026 yangbobo2021
from itertools import permutations

from .cartage import RouteCase
from .road import asset_data, driver_data, scope


def edge(a="A", b="B", **kw):
    return dict(
        dict(origin=a, destination=b, km=10, drive=12, gross=20000, clearance="4.5", toll="2.50"),
        **kw,
    )


def network(keys="ABCD", **kw):
    return [edge(a, b, **kw) for a, b in permutations(keys, 2)]


class PlanningCase(RouteCase):
    def register(self, ref="MAP-1", code=201, **kw):
        return self.add(
            "road-matrices",
            dict(
                dict(
                    reference=ref,
                    provider="Operator routing team",
                    start=self.t(-500),
                    end=self.t(2000),
                    currency="GBP",
                    classes=[dict(kind="rigid")],
                    categories=[dict(category="general")],
                    **self.proof,
                ),
                **kw,
            ),
            code,
        )

    def matrix(self, ref="MAP-1", arcs=None, **kw):
        r = self.register(ref, arcs=network() if arcs is None else arcs, **kw)
        self.review(r)
        return r

    def second_shift(self, **kw):
        other = self.add("drivers", driver_data(self.fleet, "L2"))
        self.permit(other, **scope())
        asset = self.add("road-assets", asset_data(self.fleet, "TR2"))
        self.permit(asset, **scope())
        return self.plan(driver=other["id"], power=asset["id"], **kw)

    def team(self, duty, origin=None, destination=None, **kw):
        return dict(
            dict(
                shift=duty["id"],
                origin=(origin or self.a)["id"],
                destination=(destination or self.a)["id"],
                depart=self.t(8),
                fixed=20,
                per_km="0.75",
                hourly=60,
            ),
            **kw,
        )

    def solve(self, matrix, orders, teams, code=200, **kw):
        inp = dict(
            dict(matrix=matrix["id"], orders=[dict(order=o["id"]) for o in orders], teams=teams),
            **kw,
        )
        result = self.add("route-plans", inp, code, "solve")
        if code == 200:
            return result["preview"]["options"]

    def reserve(self, option, code=201, **kw):
        return self.add(
            "route-plans", dict({**option["values"], **self.proof}, **kw), code, "reserve"
        )

    def stage(self, **kw):
        duty = self.plan()
        order = self.move(**kw)
        m = self.matrix()
        option = self.solve(m, [order], [self.team(duty)])[0]
        plan = self.reserve(option)
        key = self.extra(plan)["runs"][0]
        run = dict(id=key, link=f"/work/road-runs/{key}")
        return duty, order, m, plan, run
