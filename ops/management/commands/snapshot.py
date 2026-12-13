# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Backup, verify or restore Portfold to a new file / PostgreSQL database."""

import sqlite3
from pathlib import Path

import psycopg
from django.core.management.base import BaseCommand, CommandError

from ...continuity.archive import backup, restore, verify


class Command(BaseCommand):
    help = "Create or verify a private backup, or restore a trusted backup to a NEW destination."
    requires_system_checks = []

    def add_arguments(self, parser):
        modes = parser.add_subparsers(dest="mode", required=True)
        modes.add_parser("backup").add_argument("--output", type=Path)
        modes.add_parser("verify").add_argument("file", type=Path)
        restore = modes.add_parser("restore")
        restore.add_argument("file", type=Path)
        restore.add_argument("--to", required=True)

    def handle(self, *args, **options):
        try:
            self.run_command(**options)
        except (FileExistsError, psycopg.errors.DuplicateDatabase) as err:
            raise CommandError("Destination already exists. Use a new destination.") from err
        except (sqlite3.Error, OSError, ValueError) as err:
            raise CommandError(f"Unable to process snapshot: {err}") from err
        except psycopg.Error as err:
            raise CommandError(
                "Cannot create or connect to database. Check PostgreSQL settings and privileges."
            ) from err

    def run_command(self, mode, **options):
        if mode == "backup":
            self.stdout.write(str(backup(options["output"])))
            return
        path = options["file"].absolute()
        meta = verify(path) if mode == "verify" else restore(path, options["to"])
        if mode == "verify":
            self.stdout.write(
                f"Verified {meta['engine']} archive {meta['size']} bytes {meta['sha256']}"
            )
            if meta["engine"] == "postgresql":
                self.stdout.write(
                    "Archive checksum and catalogue only. Restore to compare database contents."
                )
        else:
            self.stdout.write(
                f"Restored to {options['to']}. Sessions and invitations cleared. Database settings unchanged."
            )
        if meta["version"] == 1:
            self.stdout.write("Legacy backup. No business content inventory is available.")
        elif mode == "restore" or meta["engine"] == "sqlite3":
            proof = meta["inventory"]
            self.stdout.write(
                f"Content matched {len(proof['tables'])} tables, {proof['rows']} rows, {proof['files']} binary values. {proof['sha256']}"
            )
