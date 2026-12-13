# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta

from django.utils import timezone

from ops.models import Membership, Role
from ops.road.models import Fleet, RoadAsset, RoadDriver

from .boards import BoardCase


def when(minutes=0):
    return (timezone.now() + timedelta(minutes=minutes)).isoformat()


def fleet_data(code="WEST", **kw):
    return dict(
        dict(
            code=code,
            name=code + " transport",
            kind="own",
            home="GBLHR",
            zone="Europe/London",
            insurance=True,
            evidence="Operating agreement",
        ),
        **kw,
    )


def driver_data(fleet, code="L1", **kw):
    return dict(
        dict(
            fleet=fleet["id"],
            code=code,
            name="Kai " + code,
            issuer="GB",
            identity="FILE-" + code,
            base="GBLHR",
            evidence="Identity verified",
        ),
        **kw,
    )


def asset_data(fleet, code="TR1", kind="rigid", **kw):
    common = dict(
        fleet=fleet["id"],
        code=code,
        registration="WEST " + code,
        issuer="GB",
        base="GBLHR",
        kind=kind,
        configuration="box",
        tare="4000",
        capacity="9000",
        overall="3.7",
        volume="32",
        pallets=10,
        length="7",
        width="2.3",
        height="2.2",
        last_at=when(-3000),
        km="32000",
        inspect_by=str(timezone.localdate() + timedelta(days=100)),
        service_km="37000",
        evidence="Fleet book",
    )
    if kind == "tractor":
        common.update(configuration="prime", capacity="27000")
    if kind in ("tractor", "chassis", "trailer"):
        common.update(coupling="T")
    if kind == "chassis":
        common.update(configuration="container", sizes=[{"size": "40HQ"}], capacity="20000")
    if kind in ("tractor", "chassis"):
        for k in ("volume", "pallets", "length", "width", "height"):
            common.pop(k)
    return dict(common, **kw)


def scope(areas=("GB",), cats=("general",)):
    return dict(
        countries=[dict(country=k) for k in areas], categories=[dict(category=k) for k in cats]
    )


class RoadCase(BoardCase):
    extensions = ("road",)

    def setUp(self):
        super().setUp()
        self.supervisor = self.member(Role.MANAGER)
        self.desk = self.member(Role.DISPATCH)
        self.customer = self.create("customers", dict(name="Greenhouse Books"))
        self.today = timezone.localdate()
        self.tomorrow = str(self.today + timedelta(days=1))
        self.proof = dict(evidence="Checked with issuer")
        self.agree = dict(decision="accept", **self.proof)
        self.fleet = self.add("fleets", fleet_data())
        self.driver = self.add("drivers", driver_data(self.fleet))
        self.asset = self.add("road-assets", asset_data(self.fleet))

    def key(self, user):
        return Membership.objects.get(workspace=self.workspace, user=user).pk

    def at(self, n):
        return str(self.today + timedelta(days=n))

    def party(self, user=None, workspace=None):
        self.use(user or self.owner, workspace or self.workspace)

    def review(self, r, d=None, code=200):
        self.party(self.supervisor)
        res = self.act(r, "review", d or self.agree, code)
        self.party()
        return res

    def file(self, r, kind="", **kw):
        data = dict(
            reference=r["number"] + "-" + kind,
            issuer="Verified provider",
            start=self.at(-30),
            end=self.at(70),
            **self.proof,
            **scope(),
        )
        if kind:
            data["kind"] = kind
        if r["slug"] == "drivers":
            data["types"] = [dict(type="rigid")]
        return self.act(r, "file", dict(data, **kw))

    def permit(self, r, kind="", **kw):
        paper = self.file(r, kind, **kw)
        self.review(paper)
        return paper

    def ready(self, fleet=None, driver=None, asset=None, types=("rigid",), **kw):
        f = fleet or self.fleet
        self.authority = self.permit(f, "operator", **kw)
        self.cover = self.permit(f, "insurance", **kw)
        self.licence = self.permit(driver or self.driver, types=[dict(type=x) for x in types], **kw)
        self.registration = self.permit(asset or self.asset, **kw)

    def objects(self):
        return (
            Fleet.objects.get(pk=self.fleet["id"]),
            RoadDriver.objects.get(pk=self.driver["id"]),
            RoadAsset.objects.get(pk=self.asset["id"]),
        )

    def gaps(self, r, **kw):
        args = dict(start=when(60), end=when(120), **scope())
        if r["slug"] == "drivers":
            args["power"] = "rigid"
        first = self.act(r, "check", dict(args, **kw))["preview"]["options"][0]
        return [x[2]["value"][0] for x in first["sections"][0]["rows"] if x[1]["tone"] == "blocked"]


class ShiftCase(RoadCase):
    def setUp(self):
        super().setUp()
        self.base = timezone.now().replace(second=0, microsecond=0)
        self.ready()
        self.policy = self.rule()

    def t(self, n):
        return (self.base + timedelta(minutes=n)).isoformat()

    def rule_data(self, ref="LAB1", **kw):
        return dict(
            dict(
                fleet=self.fleet["id"],
                reference=ref,
                start=self.at(-30),
                end=self.at(70),
                countries=[dict(country="GB")],
                span=720,
                drive=480,
                continuous=120,
                pause=30,
                rest=600,
                days=7,
                window_span=4000,
                window_drive=2200,
                checks=[{"item": "Inspection memo"}, {"item": "Load release"}],
                **self.proof,
            ),
            **kw,
        )

    def rule(self, ref="LAB1", **kw):
        r = self.add("shift-rules", self.rule_data(ref, **kw))
        self.review(r)
        return r

    def plan(self, code=201, **kw):
        args = dict(
            rule=self.policy["id"],
            driver=self.driver["id"],
            power=self.asset["id"],
            start=self.t(-180),
            end=self.t(180),
            drive=180,
            km=150,
            **scope(),
            **self.proof,
        )
        return self.add("driver-duties", dict(args, **kw), code)

    def bind(self, user=None, driver=None):
        if not user:
            user = self.member(Role.DRIVER)
        self.act(driver or self.driver, "bind", dict(account=self.key(user), **self.proof))
        return user

    def accept(self, r, code=200, **kw):
        return self.act(
            r,
            "accept",
            dict(dict(person="driver", decision="accept", at=self.t(-190), **self.proof), **kw),
            code,
        )

    def begin(self, r, code=200, **kw):
        return self.act(
            r,
            "begin",
            dict(
                dict(
                    power="WEST TR1",
                    at=self.t(-180),
                    km=32000,
                    check_0_0=True,
                    check_0_1=True,
                    **self.proof,
                ),
                **kw,
            ),
            code,
        )

    def activity(self, r, n, kind="work", person="", code=200):
        return self.act(
            r, "activity", dict(at=self.t(n), activity=kind, person=person, **self.proof), code
        )

    def finish(self, r, code=200, **kw):
        return self.act(r, "finish", dict(dict(at=self.t(0), km=32120, **self.proof), **kw), code)
