# SPDX-FileCopyrightText: 2026 yangbobo2021
import os
from hashlib import sha256
from tempfile import NamedTemporaryFile

import httpx
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import ValidationError

from ...cds import schemas
from ...cds.releases import PATHS, REVISION


class Command(BaseCommand):
    help = "Check an installed HMRC CDS schema set. Use --install to fetch the pinned public XSDs."

    def add_arguments(self, p):
        p.add_argument("--version-cds", choices=tuple(PATHS), default="1.0")
        p.add_argument("--install", action="store_true")

    def handle(self, *args, **kw):
        version = kw["version_cds"]
        if kw["install"]:
            base = schemas.directory() / version / "schemas"
            root = f"https://raw.githubusercontent.com/hmrc/customs-declarations/{REVISION}/public/api/conf/{version}/schemas/"
            with httpx.Client(timeout=30) as client:
                for name, expected in PATHS[version].items():
                    dest = base / name
                    if dest.is_file() and sha256(dest.read_bytes()).hexdigest() == expected:
                        continue
                    try:
                        data = client.get(root + name).raise_for_status().content
                    except httpx.HTTPError as exc:
                        raise CommandError(f"CDS schema download unavailable for {name}") from exc
                    if sha256(data).hexdigest() != expected:
                        raise CommandError(f"Unexpected schema edition for {name}")
                    dest.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
                    with NamedTemporaryFile(dir=dest.parent, delete=False) as f:
                        f.write(data)
                    os.replace(f.name, dest)
        try:
            schemas.check_files(schemas.directory(), version)
            schemas.schema(version)
            schemas.schema(version, True)
        except ValidationError as exc:
            raise CommandError(str(exc.detail)) from exc
        self.stdout.write(f"CDS {version} · {len(PATHS[version])} verified files · {REVISION}")
