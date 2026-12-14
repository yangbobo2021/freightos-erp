# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Protect both installation paths against drift in the frozen schema history."""

from django.db import migrations
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase


class Installation(SimpleTestCase):
    def test_fresh_and_legacy_migration_plans_resolve_the_same_schema(self):
        old = MigrationLoader(None, replace_migrations=False)
        new = MigrationLoader(None)
        base = ("ops", "0001_squashed_0157")
        target = ("ops", "0157_packing_lineage")
        original = [node for node in old.graph.forwards_plan(target) if node[0] == "ops"]
        self.assertEqual(new.graph.nodes[base].replaces, original)
        self.assertEqual(len(original), 157)
        conversions = []
        for key in original:
            for op in old.graph.nodes[key].operations:
                if isinstance(op, migrations.RunPython):
                    conversions.append((key[1][:4], op.code.__name__))
                else:
                    self.assertIsInstance(
                        op,
                        (
                            migrations.CreateModel,
                            migrations.AddConstraint,
                            migrations.RemoveConstraint,
                            migrations.AddField,
                            migrations.AlterField,
                            migrations.AddIndex,
                        ),
                    )
        self.assertEqual(
            conversions,
            [
                ("0026", "retain_contracts"),
                ("0061", "link_existing"),
                ("0072", "import_receipts"),
                ("0108", "legacy"),
                ("0110", "backfill"),
            ],
        )
        before = old.project_state(target).models
        after = new.project_state(base).models
        self.assertEqual(before.keys(), after.keys())
        for name in before:
            self.assertEqual(before[name], after[name], name)
