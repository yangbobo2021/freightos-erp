# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A forwarder can receive work and settle without also operating an independent business."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from ops import product
from ops.boards.views import BOARDS
from ops.models import Role
from scripts.reference_scope import BASE, read_csv, selected
from scripts.responsibilities import TARGET, check, partition, render

from .base import BusinessCase


class ForwardingDirectory(BusinessCase):
    def test_each_recorded_duty_is_open_to_its_office_role_and_only_base_work_is_listed(self):
        duties = read_csv(BASE / "boards.csv")
        assigned = {r["board"]: r["role"] for r in duties}
        self.assertFalse(self.workspace.extensions)
        self.assertFalse(self.remote.extensions)
        self.assertEqual(len(assigned), len(duties))
        # The register is independent of the API and its board scope switch.
        self.assertTrue(
            {
                "air-bookings",
                "ocean-bookings",
                "carrier-orders",
                "broker-cases",
                "hub-runs",
                "exchange-rates",
            }
            <= assigned.keys()
        )
        self.assertFalse(
            {
                "drivers",
                "fleets",
                "stock-counts",
                "yards",
                "liner-voyages",
                "orders",
                "tariff-books",
                "rail-stays",
                "river-fleet",
            }
            & assigned.keys()
        )
        for ws in (self.workspace, self.remote):
            self.use(self.owner, ws)
            menu = self.call("get", "work")
            names = [item["slug"] for group in menu for item in group["boards"]]
            self.assertCountEqual(names, assigned)
        for role in Role:
            if role in product.FIELD or role in (Role.ADMIN, Role.HR):
                continue
            self.use(self.member(role), self.workspace)
            menu = self.call("get", "work")
            shown = [item["slug"] for group in menu for item in group["boards"]]
            eligible = [slug for slug in assigned if role in BOARDS[slug].read]
            self.assertCountEqual(shown, eligible)
            for slug, owner in assigned.items():
                if owner != role:
                    continue
                self.assertIn(slug, shown)
                result = self.call("get", "work/" + slug)
                self.assertEqual(result["slug"], slug)
                self.assertEqual(result["title"], BOARDS[slug].info()["title"])
        for ws in (self.workspace, self.remote):
            ws.refresh_from_db()
            self.assertEqual(ws.extensions, [])
            self.assertEqual(ws.retained_extensions, [])


class OperatingBoundary(SimpleTestCase):
    def test_boundary_covers_every_specialist_operation_and_distinguishes_deferred_business(self):
        rows = read_csv(BASE / "boards.csv")
        outcomes = read_csv(BASE / "outcomes.csv")
        core = {r["id"] for r in selected(outcomes, "base")}
        base, extensions = partition(BOARDS, rows, outcomes)
        self.assertEqual(len(base), len(rows))
        self.assertEqual(set(base), product.BASE)
        for row in rows:
            self.assertTrue(row["decision"].strip())
            self.assertTrue(set(row["goals"].split()) <= core)
            self.assertTrue(row["goals"].split())
            board = BOARDS[row["board"]]
            self.assertIn(row["role"], board.read)
            self.assertTrue(
                row["role"] in board.write
                or any(row["role"] in (cmd.roles or ()) for cmd in board.commands.values())
            )
        self.assertEqual(
            set(extensions),
            {"supply", "customs", "stock", "road", "yard", "rail", "river", "liner"},
        )
        independent = [key for values in extensions.values() for key in values]
        self.assertCountEqual([*base, *independent], BOARDS.keys())
        self.assertFalse(base.keys() & set(independent))
        for name, slugs in extensions.items():
            self.assertTrue(slugs)
            for slug in slugs:
                self.assertEqual(product.option(BOARDS[slug]), name)
        self.assertIn("fleets", extensions["road"])
        self.assertIn("yards", extensions["yard"])
        self.assertIn("stock-counts", extensions["stock"])
        self.assertIn("return-refunds", extensions["stock"])
        self.assertIn("liner-voyages", extensions["liner"])
        self.assertIn("orders", extensions["supply"])
        self.assertIn("rail-stays", extensions["rail"])
        self.assertIn("river-fleet", extensions["river"])
        self.assertIn("tariff-books", extensions["customs"])
        self.assertEqual(product.REQUIRES, {"stock": ("supply",), "yard": ("road",)})
        text = render(base, extensions)
        self.assertEqual(TARGET.read_text(encoding="utf-8"), text)
        for row in rows:
            self.assertIn(row["decision"], text)
        for key in independent:
            self.assertIn(BOARDS[key].info()["title"][0], text)

    def test_unexplained_duplicate_misclassified_and_unusable_work_fail_review(self):
        def rejects(slug):
            # "orders" must never match "carrier-orders".
            return self.assertRaisesRegex(ValueError, rf"(?<![\w-]){re.escape(slug)}(?![\w-])")

        valid = read_csv(BASE / "boards.csv")
        goals = read_csv(BASE / "outcomes.csv")
        for slug in sorted(product.BASE):
            target = next(row for row in valid if row["board"] == slug)
            others = [row for row in valid if row["board"] != slug]
            with rejects(slug):
                partition(BOARDS, others, goals)
            for wrong in (
                dict(decision=" "),
                dict(decision=None),
                dict(goals=None),
                dict(role="viewer"),
                dict(role="driver"),
                dict(role="nobody"),
                dict(goals="A015"),
                dict(goals="F099"),
                dict(goals="G001 T002"),
                dict(goals=""),
                dict(goals="G001 G001"),
            ):
                with rejects(slug):
                    partition(BOARDS, [*others, {**target, **wrong}], goals)
            with rejects(slug):
                partition(BOARDS, [*valid, target], goals)
        for slug in sorted(set(BOARDS) - product.BASE | {"not-a-board"}):
            with rejects(slug):
                partition(BOARDS, [*valid, dict(valid[0], board=slug)], goals)
        with TemporaryDirectory() as home:
            path = Path(home) / "responsibilities.md"
            path.write_text(
                TARGET.read_text(encoding="utf-8").replace("货代", "分拨", 1), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "directory changed"):
                check(target=path)
