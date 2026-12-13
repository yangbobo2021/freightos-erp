# SPDX-FileCopyrightText: 2026 yangbobo2021
from ops.road.models import RoadRun

from .road import asset_data, driver_data, fleet_data
from .trips import TripCase


def rule(basis="base", rate="40", **kw):
    return dict(dict(code=basis.upper(), label="Fee " + basis, basis=basis, rate=rate), **kw)


class HaulCase(TripCase):
    def card(self, reference="BASE", code=201, **kw):
        data = dict(
            reference=reference,
            side="customer",
            party=self.customer["id"],
            start=self.at(-4),
            end=self.at(9),
            currency="GBP",
            terms=[rule()],
            **self.proof,
        )
        return self.add("road-tariffs", dict(data, **kw), code)

    def tariff(self, *args, **kwargs):
        r = self.card(*args, **kwargs)
        self.review(r)
        return r

    def cost(self, selection="customer", order=None, code=200, board="road-tariffs"):
        reply = self.add(
            board, dict(run=self.trip["id"], selection=selection, order=order), code, "calculate"
        )
        if code == 200:
            return reply["preview"]["options"][0]

    def contract_fleet(self):
        self.vendor = self.create("customers", {"name": "External fleet"})
        self.fleet = self.add(
            "fleets", fleet_data("OUT", kind="contract", partner=self.vendor["id"])
        )
        self.driver = self.add("drivers", driver_data(self.fleet, "OUT-D"))
        self.asset = self.add("road-assets", asset_data(self.fleet, "OUT-V", registration="OUT V"))
        self.ready()
        self.policy = self.rule(ref="OUT-R")

    def pooled(self):
        self.duty = self.plan()
        orders = [self.move(), self.move("BIG", weight="600")]
        self.road = self.matrix()
        self.schedule = self.reserve(self.solve(self.road, orders, [self.team(self.duty)])[0])
        run = RoadRun.objects.get()
        self.trip = dict(link=f"/work/road-runs/{run.pk}", id=run.pk)
        self.offer()
        self.do("respond", -183, decision="accept")
        self.begin(self.duty, power=run.shift.power.registration)
        self.do("begin", -133, plate=run.shift.power.registration, site="A", km=32000)
        for x, n in zip(
            run.stops.order_by("sequence").select_related("order", "place"),
            [-132, -122, -98, -87, -62],
            strict=True,
        ):
            self.point(
                "arrive",
                x.sequence,
                n,
                site=x.place.code,
                km=32000 if x.kind == "pickup" else 32010 if x.kind == "drop" else 32022,
            )
            if x.order:
                self.order = next(t for t in orders if t["id"] == x.order_id)
                self.point("work", x.sequence, n + 1, site=x.place.code)
                self.batch(x.sequence, n + 7, "P-" + str(x.sequence), site=x.place.code)
                self.point("leave", x.sequence, n + 8, site=x.place.code)
        return orders
