# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Stage an authorized tariff edition. The UK query sends only a supplied item code."""

import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ops.access import record_event
from ops.boards.base import Board
from ops.continuity.gate import require_active
from ops.controls.registers import TEAM
from ops.facts.capture import host_write
from ops.models import Membership, Workspace
from ops.regions import COUNTRY_CODES
from ops.tariff.parsing import BRITISH, FLOWS, LIMIT, stage


def read_uk(code):
    if not re.fullmatch("[0-9]{10}", code):
        raise CommandError("UK item lookup requires ten digits.")
    payload = bytearray()
    try:
        with httpx.stream(
            "GET",
            BRITISH + code,
            headers={"Accept": "application/json"},
            timeout=25,
            follow_redirects=False,
        ) as reply:
            reply.raise_for_status()
            for block in reply.iter_bytes(65536):
                payload.extend(block)
                if len(payload) > LIMIT:
                    raise CommandError("Unexpectedly large response.")
    except httpx.HTTPError as exc:
        raise CommandError(
            "Official UK item unavailable. Check the code, rate limit or data access."
        ) from exc
    return bytes(payload)


class Command(BaseCommand):
    help = "Stage a versioned tariff for independent review."

    def add_arguments(self, parser):
        choice = parser.add_mutually_exclusive_group(required=True)
        choice.add_argument("--hts-json", type=Path)
        choice.add_argument("--uk-code")
        choice.add_argument("--csv", type=Path)
        parser.add_argument("--code", default="")
        parser.add_argument("--jurisdiction", default="")
        parser.add_argument("--flow", choices=list(FLOWS), required=True)
        parser.add_argument("--source", default="")
        parser.add_argument("--valid-from", type=date.fromisoformat, required=True)
        parser.add_argument("--valid-until", type=date.fromisoformat, required=True)
        parser.add_argument("--edition", required=True)
        parser.add_argument("--evidence", required=True)
        parser.add_argument("--workspace", type=int, required=True)
        parser.add_argument("--actor", required=True)

    def handle(self, *args, **d):
        require_active()
        users = Membership.objects.filter(
            user__username=d["actor"],
            active=True,
            user__is_active=True,
            workspace_id=d["workspace"],
            role__in=TEAM,
        )
        who = users.select_related("workspace").first()
        if not who:
            raise CommandError("Operator has no access to this workspace.")
        values = {
            k: d[k].strip() if isinstance(d[k], str) else d[k]
            for k in (
                "code",
                "jurisdiction",
                "flow",
                "source",
                "valid_from",
                "valid_until",
                "edition",
                "evidence",
            )
        }
        if d["uk_code"] is not None:
            if d["code"] or d["source"] or d["jurisdiction"]:
                raise CommandError("UK data source and country are fixed.")
            if (
                not d["valid_from"]
                <= timezone.localdate(timezone=ZoneInfo(who.workspace.time_zone))
                <= d["valid_until"]
            ):
                raise CommandError(
                    "Use an applicable window including today's date for an online lookup."
                )
            values.update(
                code="UK-API-" + d["flow"][0].upper() + "-" + d["uk_code"],
                jurisdiction="GB",
                source=BRITISH + d["uk_code"],
                format="uk",
            )
            raw = read_uk(d["uk_code"])
        else:
            if d["hts_json"]:
                if d["flow"] != "import" or d["code"] or d["jurisdiction"]:
                    raise CommandError("US HTS is limited to US imports.")
                values.update(format="hts", jurisdiction="US", code="US-HTS")
            else:
                values.update(
                    format="csv",
                    jurisdiction=d["jurisdiction"].strip().upper(),
                    code=d["code"].strip().upper(),
                )
            try:
                with (d["hts_json"] or d["csv"]).open("rb") as handle:
                    raw = handle.read(LIMIT + 1)
            except OSError as exc:
                raise CommandError("Cannot open the data file.") from exc
        if values["jurisdiction"] not in COUNTRY_CODES:
            raise CommandError("Invalid jurisdiction.")
        for k, n in (("code", 36), ("source", 300), ("edition", 80), ("evidence", 300)):
            if not 0 < len(values[k]) <= n:
                raise CommandError("Check " + k)
        try:
            with transaction.atomic():
                require_active()
                ws = Workspace.objects.select_for_update().get(pk=d["workspace"])
                user = users.select_related("user").first()
                if not user:
                    raise CommandError("Access changed before staging.")
                req = SimpleNamespace(workspace=ws, member=user, user=user.user)
                with host_write(req, "sync_tariff"):
                    book = stage(Board(req), values, raw)
                    record_event(
                        req,
                        book,
                        "import_tariff",
                        sha256=book.checksum,
                        rows=book.rows,
                        evidence=book.evidence,
                    )
        except ValidationError as err:
            raise CommandError(str(err.detail)) from err
        self.stdout.write(
            f"{book.number} · {book.code} · {book.rows} items · {book.usable} candidates · {book.checksum} · review required"
        )
