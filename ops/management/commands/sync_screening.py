# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Stage an authorized offline file or a fresh public ITA CSV. No client names leave Portfold."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import ValidationError

from ops.access import LEADS, record_event
from ops.boards.base import Board
from ops.continuity.gate import require_active
from ops.controls.sources import CSL, CSL_CODE, LIMIT, stage
from ops.facts.capture import host_write
from ops.models import Membership, Role, Workspace


def fetch_csl():
    payload = bytearray()
    try:
        with httpx.stream(
            "GET", CSL, timeout=40, follow_redirects=False, headers={"Accept-Encoding": "identity"}
        ) as res:
            res.raise_for_status()
            for part in res.iter_bytes(65536):
                if len(payload) + len(part) > LIMIT:
                    raise CommandError("The published file is larger than 64 MiB.")
                payload.extend(part)
            if res.headers.get("Content-Length") and not res.headers.get("Content-Encoding"):
                if str(len(payload)) != res.headers["Content-Length"]:
                    raise CommandError("Incomplete response.")
    except httpx.HTTPError as exc:
        raise CommandError(
            "Could not retrieve the official ITA CSV. Previous lists are unchanged."
        ) from exc
    return bytes(payload)


class Command(BaseCommand):
    help = "Create a pending list edition with provenance. A second authorized user must review it."

    def add_arguments(self, parser):
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument(
            "--us-csl", action="store_true", help="Retrieve public ITA Consolidated Screening List"
        )
        source.add_argument("--file", type=Path)
        parser.add_argument("--code", default="")
        parser.add_argument("--publisher", default="")
        parser.add_argument("--as-of", type=date.fromisoformat, required=True)
        parser.add_argument("--review-by", type=date.fromisoformat, required=True)
        parser.add_argument("--edition", required=True)
        parser.add_argument("--evidence", required=True)
        parser.add_argument("--workspace", required=True, type=int)
        parser.add_argument("--actor", required=True)

    def handle(self, *args, **d):
        require_active()
        users = Membership.objects.filter(
            workspace_id=d["workspace"],
            user__username=d["actor"],
            user__is_active=True,
            active=True,
            role__in=(*LEADS, Role.CUSTOMS),
        )
        if not users.exists():
            raise CommandError("The operator lacks access to this workspace.")
        public = d["us_csl"]
        code = CSL_CODE if public else d["code"].strip().upper()
        if public and (d["code"] or d["publisher"]):
            raise CommandError("US CSL uses fixed code and publisher.")
        values = dict(
            code=code,
            edition=d["edition"].strip(),
            publisher=CSL if public else d["publisher"].strip(),
            evidence=d["evidence"].strip(),
            as_of=d["as_of"],
            review_by=d["review_by"],
        )
        for name, limit in [("code", 32), ("edition", 80), ("publisher", 240), ("evidence", 300)]:
            if not values[name] or len(values[name]) > limit:
                raise CommandError("Check " + name)
        if public:
            raw = fetch_csl()
        else:
            try:
                with d["file"].open("rb") as handle:
                    raw = handle.read(LIMIT + 1)
            except OSError as exc:
                raise CommandError("Cannot read CSV file.") from exc
        try:
            with transaction.atomic():
                require_active()
                ws = Workspace.objects.select_for_update().get(pk=d["workspace"])
                member = users.select_related("user").first()
                if not member:
                    raise CommandError("Access changed before staging.")
                request = SimpleNamespace(workspace=ws, member=member, user=member.user)
                with host_write(request, "sync_screening"):
                    obj = stage(
                        Board(request), raw, values, "csl" if code == CSL_CODE else "csv", public
                    )
                    record_event(
                        request,
                        obj,
                        "stage_list",
                        obj.number,
                        source=code,
                        sha256=obj.checksum,
                        rows=obj.rows,
                        fetched=public,
                    )
        except ValidationError as exc:
            raise CommandError(str(exc.detail)) from exc
        self.stdout.write(
            f"{obj.number} · {obj.code} · {obj.rows} rows · {obj.aliases} aliases · {obj.unsearchable} unsearchable · {obj.checksum} · review required"
        )
