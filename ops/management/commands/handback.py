# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Managed return from a deployment host. No HTTP route and no implicit destination."""

from pathlib import Path

from django.core.management.base import BaseCommand

from ops.continuity.handback import publish


class Command(BaseCommand):
    help = "Export a single organization's records and originals with an independent reader."

    def add_arguments(self, parser):
        parser.add_argument("--workspace", type=int, required=True)
        parser.add_argument("--name", required=True, help="Exact workspace name")
        parser.add_argument(
            "--admin",
            type=int,
            required=True,
            help="Local administrator membership ID on the written authorization",
        )
        parser.add_argument(
            "--evidence", required=True, help="Authorization ticket, no passwords or personal data"
        )
        parser.add_argument("--output", type=Path, required=True, help="A new private ZIP file")

    def handle(self, **opts):
        report, checksum = publish(
            opts["output"], **{k: opts[k] for k in ("workspace", "name", "admin", "evidence")}
        )
        counts = report["counts"]
        self.stdout.write(
            f"Workspace {report['workspace']['id']} · ticket {report['ticket']} · {counts['rows']} records · {counts['files']} originals · {counts['bytes']} bytes"
        )
        self.stdout.write(f"SHA-256 {checksum}")
