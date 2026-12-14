# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicitly promote an offline SQLite snapshot to a newly named, paused PostgreSQL database."""

import json
import sqlite3
from pathlib import Path

import psycopg
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from ops.continuity.relocate import relocate


class Command(BaseCommand):
    help = "Preview a local snapshot on the destination host, then confirm to build a new database."

    def add_arguments(self, p):
        p.add_argument("file", type=Path)
        p.add_argument("--to", required=True)
        p.add_argument("--sha256", required=True)
        p.add_argument("--confirm", help="Digest from the latest preview on this host")
        p.add_argument("--evidence", default="", help="Approved change reference")

    def handle(self, **opts):
        try:
            result = relocate(
                opts["file"], opts["to"], opts["sha256"], opts["confirm"], opts["evidence"]
            )
        except (KeyError, ValueError, OSError, TypeError, sqlite3.Error) as err:
            raise CommandError("Check the snapshot, its manifest and the exact release.") from err
        except (psycopg.Error, DatabaseError):
            raise CommandError(
                "PostgreSQL staging failed. Verify privileges and database settings."
            ) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
