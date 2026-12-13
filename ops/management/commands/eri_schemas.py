# SPDX-FileCopyrightText: 2026 yangbobo2021
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import ValidationError

from ...river import eri_schema as xsd


def download(key):
    with httpx.Client(
        transport=httpx.HTTPTransport(retries=2), timeout=45, follow_redirects=True
    ) as client:
        response = client.get(xsd.source(key))
        response.raise_for_status()
        return response.content


class Command(BaseCommand):
    help = "Install and verify CESNI ES-RIS 2025/1 ERIVOY, ERINOT and ERIRSP schemas."

    def add_arguments(self, p):
        p.add_argument("--install", action="store_true")
        p.add_argument("--source", type=Path)

    def handle(self, *args, **options):
        src = Path(options["source"]) if options["source"] else None
        try:
            root = xsd.folder()
            files = {}
            for key in xsd.DIGESTS:
                name = key + ".xsd"
                if src:
                    path = src / name
                    raw = (path if path.exists() else src / (key.upper() + ".xsd")).read_bytes()
                else:
                    try:
                        xsd.schema(key)
                        continue
                    except ValidationError:
                        if not options["install"]:
                            raise
                        raw = download(key)
                xsd.compile_one(key, raw)
                files[name] = raw
            if files:
                root.mkdir(mode=0o700, parents=True, exist_ok=True)
                for name, raw in files.items():
                    with NamedTemporaryFile(dir=root, delete=False) as tmp:
                        tmp.write(raw)
                    os.replace(tmp.name, root / name)
            for key in xsd.DIGESTS:
                xsd.schema(key)
        except (OSError, httpx.HTTPError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("CESNI ES-RIS 2025/1 · ERIVOY, ERINOT, ERIRSP 1.4 verified")
