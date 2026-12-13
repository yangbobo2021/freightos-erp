# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal
from math import prod
from random import Random
from types import SimpleNamespace
from unittest import TestCase

from django.test import tag

from ops.fulfilment.carton_fit import STRATEGIES, Item, fit
from ops.fulfilment.models import Carton, PackPlan

from .cartons import CartonCase


@tag("operator")
class GridTests(TestCase):
    def test_seeded_geometry_volume_and_no_overlap(self):
        rng = Random(78641)
        for _ in range(100):
            boxes = [
                SimpleNamespace(
                    size=(800, 600, 300),
                    outer=(830, 640, 350),
                    limit=Decimal(36),
                    tare=Decimal("0.5"),
                    code="L",
                    pk=1,
                    mixed=True,
                ),
                SimpleNamespace(
                    size=(450, 450, 250),
                    outer=(480, 470, 270),
                    limit=Decimal(20),
                    tare=Decimal("0.25"),
                    code="S",
                    pk=2,
                    mixed=True,
                ),
            ]
            items = []
            for j in range(rng.randint(1, 6)):
                p = SimpleNamespace(
                    weight=Decimal(rng.randint(1, 5)), volume=Decimal("0.0001"), sku=f"P{j}"
                )
                size = tuple(rng.randint(45, 250) for _ in range(3))
                rule = SimpleNamespace(
                    product_id=j,
                    pk=j,
                    product=p,
                    size=size,
                    group=rng.choice(["A", "A", "B"]),
                    stack=rng.choice([True, False]),
                    rotation=rng.choice(["fixed", "upright", "any"]),
                    content=Decimal(1),
                )
                items.append(Item(j, rule, Decimal(rng.randint(1, 20)), "LOT"))
            strategy = rng.choice(list(STRATEGIES))
            results, issues = fit(items, boxes, strategy)
            self.assertEqual(issues, [])
            counts = [0] * len(items)
            for carton in results:
                occupied = []
                groups = set()
                gross = carton.box.tare
                for line in carton.contents.values():
                    i = line["scan"]
                    rule = items[i].rule
                    groups.add(rule.group)
                    for grid in line["blocks"]:
                        origin, unit, q = grid["at"], grid["unit"], grid["grid"]
                        self.assertEqual(sorted(unit), sorted(rule.size))
                        if rule.rotation == "fixed":
                            self.assertEqual(tuple(unit), rule.size)
                        if rule.rotation == "upright":
                            self.assertEqual(unit[2], rule.size[2])
                        if not rule.stack:
                            self.assertEqual((q[2], origin[2]), (1, 0))
                        n = prod(q)
                        gross += n * rule.product.weight
                        counts[i] += n
                        end = [a + b * c for a, b, c in zip(origin, unit, q, strict=True)]
                        self.assertTrue(
                            all(
                                0 <= a < b <= cap
                                for a, b, cap in zip(origin, end, carton.box.size, strict=True)
                            )
                        )
                        self.assertTrue(
                            all(
                                any(end[k] <= a[k] or z[k] <= origin[k] for k in range(3))
                                for a, z in occupied
                            )
                        )
                        occupied.append((origin, end))
                self.assertEqual(len(groups), 1)
                self.assertEqual(gross, carton.weight)
                self.assertLessEqual(gross, carton.box.limit)
            self.assertEqual(counts, [x.qty for x in items])


class PlanTests(CartonCase):
    def test_warehouse_rules_rotation_gross_and_capacity(self):
        self.box(outer_width=400, status=400)
        self.box(limit=1, status=400)
        self.box(limit=4)
        rule = self.rule(length=400, width=500, height=500)
        order = self.picked(7)
        boxes = self.accept_plan(order)
        self.assertEqual(len(boxes), 3)
        self.assertEqual(self.extra(order)["state"], "packing")
        self.assertEqual(sum(x.weight for x in Carton.objects.all()), 10)
        self.assertEqual(self.extra(boxes[0])["layout"]["parts"][0]["quantity"], "3")
        self.assertEqual(self.view(rule)["heading"], rule["number"])
        self.assertEqual(len(self.view(boxes[0])["content"]["prints"]), 1)
        self.act(order, "discard-pack", self.proof)
        self.assertEqual(Carton.objects.filter(state="void").count(), 3)
        self.assertEqual(self.extra(order)["state"], "picked")
        p = self.accept_plan(order)
        self.assertEqual(len(p), 6)
        self.assertEqual(PackPlan.objects.filter(state="active").count(), 1)

    def test_rotation_required_and_revised_plan_rejected(self):
        b = self.box()
        order = self.picked(4)
        self.assertEqual(self.pack_options(order), [])
        fixed = self.rule(length=400, width=625, height=400)
        self.assertEqual(self.pack_options(order), [])
        self.act(fixed, "retire", self.proof)
        self.rule(length=400, width=625, height=400, rotation="upright", stack=False)
        data = self.pack_options(order)[0]["values"]
        self.act(b, "retire", self.proof)
        self.act(order, "approve-pack", dict(data, **self.proof), 409)
        self.assertFalse(Carton.objects.exists())
        self.box()
        boxes = self.accept_plan(order)
        self.assertEqual(len(boxes), 4)
        v = self.extra(boxes[0])["layout"]["parts"][0]
        self.assertEqual(v["blocks"][0]["unit"], [625, 400, 400])

    def test_recall_before_acceptance_and_mixed_ownership(self):
        self.rule()
        other = self.add(
            "warehouses",
            dict(code="H3", name="Other", address="St 2", place="GBLHR", zone="Europe/London"),
        )
        cn = self.terms(site=other)
        self.box(contract=cn["id"])
        r = self.picked(4)
        self.assertEqual(self.pack_options(r), [])
        self.box()
        token = self.pack_options(r)[0]["values"]
        lot = self.positions().get().lot
        self.act(
            dict(link=f"/work/stock-lots/{lot.pk}"),
            "hold",
            dict(scope="lot", reference="H", **self.proof),
        )
        self.act(r, "approve-pack", dict(token, **self.proof), 400)
        self.assertFalse(Carton.objects.exists())
