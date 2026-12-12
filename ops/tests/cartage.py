# SPDX-FileCopyrightText: 2026 yangbobo2021
from .road import ShiftCase, when


def point(code="A", lat="51.47", lon="-0.45", **kw):
    return dict(
        dict(
            code=code,
            name="Site " + code,
            kind="customer",
            place="GBLHR",
            zone="Europe/London",
            address="Warehouse " + code,
            lat=lat,
            lon=lon,
            always=True,
            evidence="Managed address",
        ),
        **kw,
    )


def cartage(customer, source, target, ref="PLAN", **kw):
    return dict(
        dict(
            customer=customer["id"],
            kind="ltl",
            purpose="main",
            reference=ref,
            loading=source["id"],
            unloading=target["id"],
            goods="Books",
            packages=5,
            weight="300",
            volume="1.2",
            ready=when(-12),
            collect_by=when(120),
            due_from=when(30),
            due=when(360),
            load_time=15,
            unload_time=15,
            evidence="Customer instruction",
        ),
        **kw,
    )


class RouteCase(ShiftCase):
    def setUp(self):
        super().setUp()
        self.a = self.add("road-places", point())
        self.b = self.add("road-places", point("B", "51.482", "-0.34"))
        self.c = self.add("road-places", point("C", "51.49", "-0.30"))
        self.d = self.add("road-places", point("D", "51.51", "-0.27"))

    def move(self, ref="BOOK", source=None, target=None, code=201, **kw):
        args = dict(
            ready=self.t(-146),
            collect_by=self.t(40),
            due_from=self.t(-100),
            due=self.t(85),
            **self.defaults(),
        )
        return self.add(
            "road-orders",
            cartage(self.customer, source or self.a, target or self.b, ref, **dict(args, **kw)),
            code,
        )

    def defaults(self):
        return dict(load_time=8, unload_time=9, pallets=2, weight="300", volume="1.2")
