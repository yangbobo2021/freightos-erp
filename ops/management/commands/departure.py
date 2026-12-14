# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Host-only instance withdrawal and audited resumption."""

import json
import sqlite3
from pathlib import Path
from zipfile import BadZipFile

import psycopg
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder

from ops.continuity import departure, gate
from ops.models import InstanceEvent


class Command(BaseCommand):
    help = "Pause, verify receipts & exercised backup, seal, or resume a whole instance."

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest="action", required=True)
        actions.add_parser(
            "status", help="Review all workspaces and the current confirmation digest"
        )
        actions.add_parser("ready", help="Fail unless the service is active")
        history = actions.add_parser(
            "history", help="Inspect recent transitions or one complete decision"
        )
        history.add_argument("--event", type=int)
        for verb, help_text in (
            ("pause", "Block new activity and invalidate sessions and outstanding invitations"),
            ("seal", "Record the completed handback and hold the service offline"),
            ("resume", "Reopen the service without restoring old sessions"),
        ):
            command = actions.add_parser(verb, help=help_text)
            command.add_argument("--evidence", required=True)
            command.add_argument("--confirm", required=True)
            if verb == "seal":
                command.add_argument("--repository", required=True, type=Path)
                command.add_argument("--archive", required=True)
                command.add_argument("--sha256", required=True)
                command.add_argument("--receipts", required=True, type=Path)

    def handle(self, action, **opts):
        try:
            if action == "ready":
                gate.require_active()
                return
            if action == "history":
                events = InstanceEvent.objects.order_by("-pk")
                if opts["event"] is None:
                    data = list(events.values("id", "state", "ticket", "created_at")[:30])
                else:
                    data = events.filter(pk=opts["event"]).values().first()
                    if not data:
                        raise CommandError("No such service transition.")
            elif action == "status":
                data = departure.current()
            else:
                data = departure.change(action, **opts)
        except (
            TypeError,
            KeyError,
            ValueError,
            OSError,
            sqlite3.Error,
            psycopg.Error,
            BadZipFile,
        ) as exc:
            raise CommandError("Check the database, acknowledgments and retained backup.") from exc
        self.stdout.write(
            json.dumps(data, cls=DjangoJSONEncoder, ensure_ascii=False, sort_keys=True, indent=2)
        )
