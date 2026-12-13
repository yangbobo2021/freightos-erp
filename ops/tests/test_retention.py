# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review retention against files produced by each configured database engine."""

import json
from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError

from ops.continuity import library

from .test_recovery import ArchiveCase


class Planned(ArchiveCase):
    def setUp(self):
        super().setUp()
        self.plan = self.root / "plan"
        self.epoch = datetime(2026, 1, 3, 2, tzinfo=UTC)
        self.change = patch("ops.continuity.library.now")
        self.clock = self.change.start()
        self.addCleanup(self.change.stop)
        self.hour(0)
        self.manage("init", "--minimum", 2, "--days", 1, "--drill-days", 3)

    def hour(self, n):
        self.clock.return_value = self.epoch + timedelta(hours=n)

    def manage(self, *args):
        data = StringIO()
        call_command("backup_plan", str(self.plan), *map(str, args), stdout=data)
        return json.loads(data.getvalue())

    def save_at(self, h):
        self.hour(h)
        selected = self.manage("run")["created"]
        self.assertIsNotNone(selected)
        return selected

    def drill(self, *args):
        name = self.destination()
        result = self.manage("exercise", "--to", name, *args)
        self.restored(name)
        self.assert_originals(name)
        return result

    def test_one_source_and_capture_per_interval_including_concurrent_checks(self):
        self.assertEqual(self.manage("status")["blocked"], ["backup_due", "exercise_due"])
        first = self.save_at(0)
        with self.assertRaisesRegex(CommandError, "already exists"):
            self.manage("init")
        with library.opened(self.plan), self.assertRaisesRegex(CommandError, "running"):
            self.manage("run")
        self.hour(23)
        self.assertIsNone(self.manage("run")["created"])
        self.assertEqual(self.manage("status")["latest"], first)
        self.hour(24)
        self.assertIn("backup_due", self.manage("status")["blocked"])
        self.assertNotEqual(first, self.save_at(24))
        with (
            patch("ops.continuity.library.source", return_value="another"),
            self.assertRaisesRegex(CommandError, "different database"),
        ):
            self.manage("run", "--force")
        self.assertEqual(len(self.manage("status")["copies"]), 2)

    def test_retire_only_reviewed_pairs_after_exercise_with_explicit_holds(self):
        a, b, c = [self.save_at(hour) for hour in (0, 24, 48)]
        stray = self.plan / "copies" / "not-owned.dump"
        stray.write_bytes(b"unmanaged")
        self.assertEqual(self.manage("preview")["eligible"], [a])
        self.assertIsNone(self.manage("preview")["confirm"])
        current = self.drill()
        self.assertEqual(current["name"], c)
        self.assertTrue(current["counts_for_schedule"])
        existing = self.plan / "copies" / c if not self.pg else ""
        if existing:
            with self.assertRaisesRegex(CommandError, "outside"):
                self.manage("exercise", "--to", existing)
        token = self.manage("preview")["confirm"]
        self.assertTrue(token)
        self.manage("hold", "--name", a, "--reason", "Pending customer review")
        self.assertEqual(self.manage("preview")["eligible"], [])
        self.manage("release", "--name", a, "--reason", "Review completed")
        with self.assertRaisesRegex(CommandError, "reviewed set"):
            self.manage("prune", "--confirm", token, "--reason", "Review completed")
        confirmed = self.manage("preview")
        self.assertNotEqual(token, confirmed["confirm"])
        self.assertEqual(
            self.manage("prune", "--confirm", confirmed["confirm"], "--reason", "Approved policy")[
                "removed"
            ],
            [a],
        )
        self.assertEqual(stray.read_bytes(), b"unmanaged")
        self.assertEqual(
            sorted(x.name for x in (self.plan / "copies").iterdir()),
            sorted((b, b + ".json", c, c + ".json", stray.name)),
        )
        receipt = (self.plan / "activity.jsonl").read_text()
        self.assertIn("Approved policy", receipt)
        activity = next(
            json.loads(line)
            for line in receipt.splitlines()
            if json.loads(line).get("action") == "exercise"
        )
        self.assertEqual(activity["files"], current["files"])
        self.assertEqual(activity["rows"], current["rows"])
        self.assertNotIn("Pre-alert", receipt)
        self.assertIsNone(self.manage("preview")["confirm"])

    def test_damaged_copy_stops_removal_but_a_new_archive_can_still_be_taken(self):
        a, b, c = [self.save_at(hour) for hour in (0, 24, 48)]
        self.drill()
        token = self.manage("preview")["confirm"]
        path = self.plan / "copies" / c
        with path.open("r+b") as output:
            output.seek(4)
            byte = output.read(1)
            output.seek(4)
            output.write(bytes([byte[0] ^ 1]))
        with self.assertRaisesRegex(CommandError, "checksum mismatch"):
            self.manage("exercise", "--to", self.destination())
        with self.assertRaisesRegex(CommandError, "blocked"):
            self.manage("prune", "--confirm", token, "--reason", "Expired")
        now = self.manage("preview")
        self.assertIn("invalid_copy", now["blocked"])
        self.assertIsNone(now["last_exercise"])
        new = self.save_at(49)
        self.assertNotIn(new, (a, b, c))
        self.assertTrue(path.exists())
        self.assertIsNone(self.manage("preview")["confirm"])
        (self.plan / "copies" / (b + ".json")).unlink()
        self.assertIn("invalid_copy", self.manage("status")["blocked"])
        self.assertNotEqual(new, self.save_at(73))

    def test_only_a_fresh_successful_restore_advances_the_exercise_deadline(self):
        a = self.save_at(0)
        self.drill()
        self.save_at(24)
        self.save_at(48)
        self.hour(49)
        current = self.manage("status")
        self.assertEqual(current["eligible"], [])
        self.assertIn("last_exercise", current["copies"][-1]["keep"])
        self.save_at(72)
        self.assertIn("exercise_due", self.manage("status")["blocked"])
        history = self.drill("--name", a)
        self.assertFalse(history["counts_for_schedule"])
        self.assertIn("exercise_due", self.manage("status")["blocked"])
        stale = self.manage("preview")
        self.assertIsNone(stale["confirm"])
        self.assertNotIn(a, stale["eligible"])
        target = self.root / "source" if not self.pg else "invalid-target"
        with self.assertRaises(CommandError):
            self.manage("exercise", "--to", target)
        self.assertEqual(self.manage("status")["next_exercise"], current["next_exercise"])
