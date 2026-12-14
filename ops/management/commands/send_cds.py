# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import APIException

from ops.continuity.gate import require_active

from ...cds import transport


class Command(BaseCommand):
    help = "Verify one approved UK CDS message. Only --send makes an external submission."

    def add_arguments(self, p):
        p.add_argument("--workspace", type=int, required=True)
        p.add_argument("--actor", required=True)
        p.add_argument("--number", required=True)
        p.add_argument("--sha256", required=True)
        p.add_argument("--environment", choices=tuple(transport.ENDPOINTS), required=True)
        p.add_argument("--send", action="store_true")

    def handle(self, *args, **d):
        require_active()
        try:
            target = (d["workspace"], d["number"], d["actor"])
            m, token = transport.reserve(*target, d["environment"], d["sha256"], d["send"])
            if token is None:
                self.stdout.write(f"{m.number} · locally verified, no transmission")
                return
            result = transport.send(m, token)
            status = transport.finish(*target, d["sha256"], result)
            if status != "sent":
                raise CommandError(
                    f"{m.number} · {status} · reconcile in CDS messages before any further action"
                )
            self.stdout.write(
                f"{m.number} · HTTP 202 · receipt recorded, official decision pending"
            )
        except APIException as exc:
            raise CommandError(str(exc.detail)) from exc
