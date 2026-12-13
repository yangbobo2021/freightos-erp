# SPDX-FileCopyrightText: 2026 yangbobo2021
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import ValidationError

from ...railnet import xsd


def download(name):
    # Official release by Git revision or, as fallback, its identical tagged blob.
    for rev in (xsd.REVISION, "8144b30e4845e07bd95c30483f482aba94014c8b"):
        try:
            raw = (
                httpx.get(
                    xsd.BASE.replace(xsd.REVISION, rev) + name, timeout=45, follow_redirects=True
                )
                .raise_for_status()
                .content
            )
            return raw
        except httpx.HTTPError:
            continue
    raise CommandError("ERA TD105 download unavailable. Use --source with the matching release.")


class Command(BaseCommand):
    help = "Install or verify pinned ERA TD105 XML catalogues, including Appendix E."

    def add_arguments(self, p):
        p.add_argument("--install", action="store_true")
        p.add_argument("--source", type=Path)

    def handle(self, *args, **options):
        source = options["source"]
        try:
            if source or options["install"]:
                try:
                    files = xsd.load() if not source else {}
                except ValidationError:
                    files = {}
                if not files:
                    files = {
                        key: (source / key).read_bytes() if source else download(key)
                        for key in xsd.HASHES
                    }
                    xsd.compile_pair(tuple(files.items()))
                    root = xsd.folder()
                    root.mkdir(mode=0o700, parents=True, exist_ok=True)
                    for name, raw in files.items():
                        with NamedTemporaryFile(dir=root, delete=False) as f:
                            f.write(raw)
                        os.replace(f.name, root / name)
            xsd.schemas()
        except (ValidationError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            f"ERA TD105 {xsd.VERSION} · {len(xsd.HASHES)} verified files · {xsd.REVISION}"
        )
