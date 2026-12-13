# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build a local catalogue from an operator-supplied edition or the public source."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import ValidationError

from ...railnet import ecn_schema as schema


class Command(BaseCommand):
    help = "Install or check the ECN 1.4 validator from the fixed 2019 CIT/OSJD recommendation."

    def add_arguments(self, p):
        p.add_argument("--install", action="store_true")
        p.add_argument("--source", type=Path)

    def handle(self, *args, **options):
        source = options["source"]
        dest = schema.location()
        try:
            if source or options["install"] and not dest.exists():
                if source:
                    data = source.read_bytes()
                else:
                    data = (
                        httpx.get(schema.SOURCE, timeout=90, follow_redirects=True)
                        .raise_for_status()
                        .content
                    )
                code = schema.extract(data)
                dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=dest.parent, delete=False) as work:
                    work.write(code)
                os.replace(work.name, dest)
            schema.catalogue()
        except (OSError, ValidationError, httpx.HTTPError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"ECN {schema.EDITION} · {schema.XSD_SUM}")
