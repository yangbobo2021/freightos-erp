# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One invocation per due check. No scheduler or deletion runs in the application."""

import json
import sqlite3
from pathlib import Path

import psycopg
from django.core.management.base import BaseCommand, CommandError

from ...continuity import library
from ...continuity.retention import prune, review


class Command(BaseCommand):
    help = "Manage one private backup directory for one database. Outputs JSON."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("directory", type=Path)
        actions = parser.add_subparsers(dest="action", required=True)
        init = actions.add_parser(
            "init", help="Create a new directory and a fixed retention policy"
        )
        for name, default in (("hours", 24), ("minimum", 7), ("days", 30), ("drill-days", 30)):
            init.add_argument("--" + name, type=int, default=default)
        run = actions.add_parser("run", help="Check whether a fresh backup is due")
        run.add_argument("--force", action="store_true", help="Save an additional copy")
        actions.add_parser(
            "status", help="Inspect metadata and deadlines without scanning archive bytes"
        )
        actions.add_parser("preview", help="Verify all copies and review eligible removals")
        exercise = actions.add_parser("exercise", help="Restore a copy to a new destination")
        exercise.add_argument("--name")
        exercise.add_argument("--to", required=True)
        for verb in ("hold", "release", "prune"):
            action = actions.add_parser(verb)
            action.add_argument("--reason", required=True)
            if verb == "prune":
                action.add_argument("--confirm", required=True)
            else:
                action.add_argument("--name", required=True)

    def handle(self, *args, **options):
        try:
            result = self.execute_action(**options)
        except FileExistsError as error:
            raise CommandError("Destination already exists. Choose an unused name.") from error
        except (ValueError, OSError, sqlite3.Error, psycopg.Error) as error:
            raise CommandError(
                "Check the plan directory, database connection and inventory."
            ) from error
        self.stdout.write(json.dumps(result, sort_keys=True, indent=2))

    def execute_action(self, directory, action, **values):
        root = directory.absolute()
        if action == "init":
            policy = library.create(
                root, **{key: values[key] for key in ("hours", "days", "minimum", "drill_days")}
            )
            return {key: value for key, value in policy.items() if key != "source"}
        with library.opened(root) as plan:
            if action == "run":
                return dict(created=plan.save(values["force"]), latest=plan.item().name)
            if action in ("status", "preview"):
                return review(plan, full=action == "preview")
            if action == "exercise":
                return plan.exercise(values["to"], values["name"])
            reason = values["reason"].strip()
            if not reason or len(reason) > 400:
                raise CommandError("Provide a reason up to 400 characters.")
            if action == "prune":
                return dict(removed=prune(plan, values["confirm"], reason))
            if not values["name"]:
                raise CommandError("Provide a backup name.")
            plan.hold(values["name"], reason, action == "hold")
            return dict(name=values["name"], held=action == "hold")
