# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check combinations through the forwarding APIs. Fixtures do not denote available services."""

from decimal import Decimal
from itertools import product
from math import ceil

from django.utils import timezone

from ops import product as offering
from ops.models import CargoLine, Charge, Shipment
from ops.movement import UNITS as PROFILES
from ops.movement import Category, Direction, Mode

from .base import BusinessCase
from .test_movement import ROUTES, UNITS

# Origin, domestic destination, international destination. Independent expected set
# forces an explicit review if a product profile changes.
LANES = {
    "air": ("CNPVG", "CNPEK", "USJFK"),
    "ocean": ("CNSHA", "CNNGB", "NLRTM"),
    "road": ("USLAX", "USSEA", "CAVAN"),
    "rail": ("DEHAM", "DEBRE", "PLWAW"),
    "parcel": ("JPNRT", "JPHND", "SGSIN"),
    "multimodal": ("BRSSZ", "BRRIO", "ARBUE"),
    "river": ("NLRTM", "NLAMS", "DEDUI"),
}
SPECIAL = "cold medical hazardous valuable project live special".split()
KINDS = (
    SPECIAL
    + "general fresh fragile liquid bulk vehicle food electronics fashion bonded mail household".split()
)
JOBS = "admin manager sales pricing ops service".split()
GOODS = "admin manager ops customs warehouse".split()
LEADS = {"admin", "manager"}
OPS = LEADS | {"ops"}
COMMERCIAL = LEADS | {"sales", "pricing", "finance", "accountant", "auditor"}
FINANCE = LEADS | {"accountant", "finance"}
ROLES = COMMERCIAL | {"ops", "service", "customs", "warehouse", "dispatch", "viewer", "hr"}


class Combinations(BusinessCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(set(offering.roles(self.workspace)), ROLES)
        self.users = {role: self.member(role) for role in sorted(ROLES)}
        self.customer = self.create("customers", {"name": "Cargo One"})["id"]

    def role(self, name):
        self.use(self.users[name], self.workspace)

    def job(self, mode, direction, category, **extra):
        start, domestic, other = LANES[mode]
        return dict(
            customer=self.customer,
            mode=mode,
            direction=direction,
            category=category,
            origin=start,
            destination=domestic if direction == "domestic" else other,
            equipment=UNITS[mode],
            quantity=1,
            goods="Consignment",
            packages=1,
            weight="100",
            volume="1.0",
            direct=True,
            booking="P-1",
            **extra,
        )

    def line(self, job):
        return dict(
            shipment=job["id"],
            goods=job["goods"],
            category=job["category"],
            country=job["origin"][:2],
            packages=job["packages"],
            package_type="CTN",
            weight=job["weight"],
            volume=job["volume"],
        )

    def test_all_freight_profiles_reconcile_to_report_across_borders(self):
        self.assertEqual(set(Mode.values), set(LANES))
        self.assertEqual(set(Direction.values), set(ROUTES))
        self.assertEqual(set(Category.values), set(KINDS))
        cases = list(product(LANES, ROUTES, KINDS))
        units = set()
        expected = {}
        contents = {}
        for index, (mode, direction, kind) in enumerate(cases):
            with self.subTest(mode=mode, direction=direction, category=kind):
                self.role(JOBS[index % len(JOBS)])
                params = self.job(mode, direction, kind)
                params["equipment"] = PROFILES[mode][index % len(PROFILES[mode])]
                params.update(
                    packages=index % 7 + 1,
                    weight=f"100.{index + 1:03d}",
                    volume=f"1.{len(cases) - index:03d}",
                )
                job = self.create("shipments", params)
                self.assertNotIn(job["id"], contents)
                self.assertNotIn(job["number"], expected)
                for field in (
                    "mode",
                    "direction",
                    "category",
                    "equipment",
                    "packages",
                    "weight",
                    "volume",
                ):
                    self.assertEqual(job[field], params[field])
                units.add((job["mode"], job["equipment"]))
                self.role(GOODS[index % len(GOODS)])
                payload = self.line(job)
                if kind == "cold":
                    payload.update(temp_min="10", temp_max="15")
                if kind in SPECIAL:
                    refusal = self.call("post", "cargo", payload, 400)
                    self.assertIn("clearance_ref", refusal)
                    payload["clearance_ref"] = f"Internal review {index}"
                line = self.create("cargo", payload)
                self.assertEqual(line["country"], params["origin"][:2])
                self.assertEqual(line["category"], kind)
                info = self.call("get", f"shipments/{job['id']}")
                self.assertEqual((info["id"], info["number"]), (job["id"], job["number"]))
                amounts = {k: params[k] for k in ("packages", "weight", "volume")}
                contents[job["id"]] = {
                    "id": line["id"],
                    "shipment": job["id"],
                    "category": kind,
                    "country": params["origin"][:2],
                    "clearance_ref": payload.get("clearance_ref", ""),
                    "void_reason": "",
                    **amounts,
                }
                self.assertEqual(info["cargo_summary"], dict(lines=1, **amounts))
                self.assertEqual(len(info["cargo_lines"]), 1)
                for view in (line, info["cargo_lines"][0]):
                    for k, v in contents[job["id"]].items():
                        self.assertEqual(view[k], v)
                expected[job["number"]] = (
                    mode,
                    direction,
                    kind,
                    params["equipment"],
                    params["origin"][:2],
                    params["destination"][:2],
                )

        self.assertEqual(
            units, {(mode, code) for mode, codes in PROFILES.items() for code in codes}
        )
        self.assertEqual(len(expected), len(cases))
        persisted = CargoLine.objects.filter(workspace=self.workspace).values(
            "id",
            "shipment",
            "category",
            "country",
            "clearance_ref",
            "void_reason",
            "packages",
            "weight",
            "volume",
        )
        self.assertEqual(len(persisted), len(cases))
        self.assertEqual(
            {
                r["shipment"]: {**r, "weight": str(r["weight"]), "volume": str(r["volume"])}
                for r in persisted
            },
            contents,
        )
        self.role("viewer")
        params = dict(report="volume", group="category", metric="jobs", group_limit=50, limit=100)
        report = self.call("get", "performance", params)
        self.assertEqual(report["current"]["count"], len(cases))
        totals = report["current"]["measures"]
        for measure, key in (("pieces", "packages"), ("kg", "weight"), ("cbm", "volume")):
            amount = sum(Decimal(r[key]) for r in contents.values())
            self.assertEqual(totals[measure]["value"], str(amount))
        self.assertEqual(
            {g["key"]: g["current"]["value"] for g in report["groups"]},
            dict.fromkeys(KINDS, str(len(LANES) * len(ROUTES))),
        )
        keys = ("mode", "direction", "category", "equipment", "from_country", "to_country")
        rows = report["results"].copy()
        for page in range(2, ceil(len(cases) / params["limit"]) + 1):
            more = self.call("get", "performance", dict(params, page=page))
            self.assertEqual(more["digest"], report["digest"])
            rows.extend(more["results"])
        self.assertEqual(len(rows), len(expected))
        self.assertEqual(
            {r["number"]: tuple(r["dimensions"][k]["key"] for k in keys) for r in rows}, expected
        )
        reply = self.call("post", "assist", dict(question="近30天票量按货类"))
        self.assertEqual(reply["proof"]["report"]["value"], str(len(cases)))

    def test_all_forwarding_roles_check_finance_analytics_ai_and_cross_office_access(self):
        job = self.job("air", "import", "general")
        first = self.create("shipments", job)
        self.use(self.owner, self.remote)
        other = self.create("customers", {"name": "Cargo South"})
        remote_job = dict(job, customer=other["id"])
        second = self.create("shipments", remote_job)
        self.assertNotEqual(second["id"], first["id"])

        def charges(target, party):
            return [
                dict(
                    shipment=target["id"],
                    direction=side,
                    item="Freight",
                    party=party,
                    currency="USD",
                    amount="42.10",
                )
                for side in ("AR", "AP")
            ]

        def remote_records():
            return [
                list(model.objects.filter(workspace=self.remote).order_by("id").values())
                for model in (Shipment, CargoLine, Charge)
            ]

        # Confirm each write is valid here when made by a member.
        self.create("cargo", self.line(second))
        for fee in charges(second, other["name"]):
            self.create("charges", fee)
        original = remote_records()
        for role, user in self.users.items():
            with self.subTest(role=role):
                self.use(user, self.workspace)
                freight = 403 if role == "hr" else 200
                commercial = 200 if role in COMMERCIAL else 403
                self.call("get", "team")
                self.call("get", "teams", status=200 if role in LEADS else 403)
                self.call("get", "shipments", status=freight)
                self.call("get", "performance", dict(report="volume"), freight)
                self.call("post", "assist", dict(question="本月票量按流向"), freight)
                for path in ("bills", "rates", "quotes", "charges"):
                    self.call("get", path, status=commercial)
                self.call("post", "assist", dict(question="按往来方看美元应付"), commercial)
                self.call("post", "shipments", job, 201 if role in JOBS else 403)
                self.call("post", "cargo", self.line(first), 201 if role in GOODS else 403)
                for fee in charges(first, "Cargo One"):
                    self.call("post", "charges", fee, 201 if role in FINANCE else 403)
                self.use(user, self.remote)
                for path in ("team", "teams", "shipments", "bills", "rates", "quotes", "charges"):
                    self.call("get", path, status=403)
                self.call("get", "performance", dict(report="volume"), 403)
                for question in ("本月票量按流向", "按往来方看美元应付"):
                    self.call("post", "assist", dict(question=question), 403)
                self.call("post", "shipments", remote_job, 403)
                self.call("post", "cargo", self.line(second), 403)
                for fee in charges(second, other["name"]):
                    self.call("post", "charges", fee, 403)
                self.assertEqual(remote_records(), original)

    def test_each_role_must_have_explicit_authority_for_each_operational_stage(self):
        today = str(timezone.localdate())
        allowed = {
            "booked": OPS,
            "loaded": OPS | {"warehouse", "dispatch"},
            "cleared": OPS | {"customs"},
            "departed": OPS | {"dispatch"},
            "arrived": OPS | {"dispatch"},
            "released": OPS | {"customs"},
            "delivered": OPS | {"dispatch"},
            "closed": LEADS,
        }
        self.assertEqual(list(allowed), ROUTES["transit"].split())
        for name in sorted(ROLES):
            self.role("admin")
            job = self.job("road", "transit", "general")
            main = self.create(
                "consols",
                dict(
                    mode=job["mode"],
                    direction=job["direction"],
                    origin=job["origin"],
                    destination=job["destination"],
                    carrier="Carrier",
                    vessel="Unit",
                    voyage="2",
                    mbl="PRIMARY-" + name,
                    etd=today,
                    eta=today,
                ),
            )
            current = self.create("shipments", dict(job, consol=main["id"]))
            path = f"shipments/{current['id']}/advance"
            for stage, roles in allowed.items():
                with self.subTest(role=name, stage=stage):
                    action = dict(stage=stage, occurred_on=today, evidence="Reviewed")
                    self.role(name)
                    if name not in roles:
                        self.call("post", path, action, 403, current["version"])
                        self.role("manager")
                    current = self.call("post", path, action, 200, current["version"])
                    self.assertEqual(current["stage"], stage)
