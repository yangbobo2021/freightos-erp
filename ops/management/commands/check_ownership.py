# SPDX-FileCopyrightText: 2026 yangbobo2021
import json

from django.core.management.base import BaseCommand, CommandError

from ops.models import Workspace
from ops.ownership.inspection import inspect_office


class Command(BaseCommand):
    help = "Read-only reconciliation of in-progress work, responsibility and continuity."

    def add_arguments(self, parser):
        scope = parser.add_mutually_exclusive_group(required=True)
        scope.add_argument("--workspace", type=int)
        scope.add_argument("--all", action="store_true")

    def handle(self, **options):
        offices = Workspace.objects.order_by("pk")
        if not options["all"]:
            offices = offices.filter(pk=options["workspace"])
            if not offices.exists():
                raise CommandError("Workspace does not exist.")
        errors = 0
        for ws in offices:
            result = inspect_office(ws)
            self.stdout.write(json.dumps(result, sort_keys=True))
            errors += sum(result["failures"].values())
        if errors:
            raise CommandError(
                f"Found {errors} responsibility discrepancies. No changes were made."
            )
