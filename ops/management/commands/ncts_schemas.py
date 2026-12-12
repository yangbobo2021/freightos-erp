# SPDX-FileCopyrightText: 2026 yangbobo2021
import os
from tempfile import NamedTemporaryFile

import httpx
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import ValidationError

from ...ncts import schema


class Command(BaseCommand):
    help = "Verify or install the pinned CTC Traders Phase 6 schema archive."

    def add_arguments(self, p):
        p.add_argument("--install", action="store_true")

    def handle(self, *args, **options):
        path = schema.file()
        try:
            if options["install"]:
                try:
                    schema.data()
                except ValidationError:
                    raw = httpx.get(schema.URL, timeout=45).raise_for_status().content
                    schema.verify(raw)
                    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
                        f.write(raw)
                    os.replace(f.name, path)
            size = schema.verify(schema.data())
        except httpx.HTTPError as exc:
            raise CommandError("HMRC NCTS archive unavailable") from exc
        except ValidationError as exc:
            raise CommandError(str(exc.detail)) from exc
        self.stdout.write(f"NCTS {schema.VERSION} · {size} files verified · {schema.REVISION}")
