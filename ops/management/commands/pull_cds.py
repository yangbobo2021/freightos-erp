# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import APIException

from ops.continuity.gate import require_active

from ...cds import pull, transport


class Command(BaseCommand):
    help = "Collect HMRC responses by conversation into the review queue. No automatic release."

    def add_arguments(self, p):
        p.add_argument("--workspace", type=int, required=True)
        p.add_argument("--actor", required=True)
        p.add_argument("--number", required=True)
        p.add_argument("--environment", choices=tuple(transport.ENDPOINTS), required=True)
        p.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **d):
        require_active()
        try:
            count, exceptions = pull.fetch(
                (d["workspace"], d["number"], d["actor"]), d["environment"], d["limit"]
            )
            self.stdout.write(
                f"CDS · {count} stored · {exceptions} mismatches · review in the inbox"
            )
        except APIException as exc:
            raise CommandError(str(exc.detail)) from exc
