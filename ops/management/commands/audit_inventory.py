# SPDX-FileCopyrightText: 2026 yangbobo2021
import json

from django.core.management.base import BaseCommand, CommandError

from ops.models import Workspace
from ops.warehouse.audit import audit


class Command(BaseCommand):
    help = "Replay signed stock entries and compare all recorded physical and reserved balances."

    def add_arguments(self, parser):
        parser.add_argument("--workspace", type=int, required=True)

    def handle(self, **options):
        ws = Workspace.objects.filter(pk=options["workspace"]).first()
        if not ws:
            raise CommandError("Workspace does not exist")
        result = audit(ws)
        self.stdout.write(json.dumps(result))
        if result["errors"]:
            raise CommandError("Stock records require reconciliation")
