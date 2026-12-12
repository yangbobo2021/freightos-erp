# SPDX-FileCopyrightText: 2026 yangbobo2021
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import ValidationError

from ...cds import notifications, schemas


class Command(BaseCommand):
    help = "Check local HMRC annotated examples without loading business records."

    def add_arguments(self, p):
        p.add_argument("--root", type=Path, required=True)
        p.add_argument("--version-cds", default="1.0", choices=("1.0", "2.0"))

    def handle(self, *args, **kw):
        root = kw["root"]
        version = kw["version_cds"]
        checked = []
        codes = set()
        warnings = []
        failures = []
        if not root.is_dir():
            raise CommandError("Select the annotated_XML_samples directory.")
        schemas.schema(version)
        schemas.schema(version, True)
        for p in sorted(root.glob("TT_IM*/TT_IM*.xml")):
            try:
                tree = schemas.parse(p.read_bytes())
                schemas.validate(tree, version)
                checked.append(str(p.relative_to(root)))
            except ValidationError:
                failures.append(p.name)
        for p in sorted(root.glob("Example_DMS_notifications/*.xml")):
            try:
                tree = schemas.parse(p.read_bytes())
                for r in schemas.nodes(tree, "Response"):
                    data = notifications.part(r)
                    codes.add(data["code"])
                    if not p.name.startswith(data["code"]):
                        warnings.append(p.name + " → " + data["code"])
            except ValidationError:
                failures.append(p.name)
        self.stdout.write(
            f"CDS {version} · {len(checked)} import XML schema checks · {len(codes)} notification codes parsed (field checks only)"
        )
        for warning in warnings:
            self.stdout.write("Filename differs from XML · " + warning)
        if not checked or not codes or failures:
            raise CommandError("Missing or failed examples · " + ", ".join(failures[:40]))
