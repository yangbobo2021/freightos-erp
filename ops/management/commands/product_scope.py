# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Inspect a workspace or set its explicit operator extensions without rewriting business data."""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ops.continuity.gate import require_active
from ops.models import Audit, Workspace
from ops.product import OPTIONS, validate


class Command(BaseCommand):
    help = "Inspect the forwarding profile or replace its explicit list of operator extensions."

    def add_arguments(self, parser):
        parser.add_argument("--workspace", type=int, required=True)
        parser.add_argument("--set", nargs="*", dest="modules", choices=tuple(OPTIONS))
        parser.add_argument("--revision", type=int)
        parser.add_argument("--evidence", help="Internal change reference")

    @transaction.atomic
    def handle(self, **opts):
        if opts["modules"] is not None:
            require_active()
        ws = Workspace.objects.select_for_update().filter(pk=opts["workspace"]).first()
        if ws is None:
            raise CommandError("公司不存在。")
        before = ws.extensions
        if opts["modules"] is not None:
            if opts["revision"] != ws.version:
                raise CommandError("请先查询最新版本并用 --revision 确认。")
            evidence = (opts["evidence"] or "").strip()
            if not 1 <= len(evidence) <= 300:
                raise CommandError("请用 --evidence 记录变更依据，最多 300 字。")
            try:
                after = validate(opts["modules"])
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
            if before != after:
                ws.retained_extensions = sorted(
                    set(ws.retained_extensions).union(before) - set(after)
                )
                ws.extensions = after
                ws.version += 1
                ws.save(update_fields=["extensions", "retained_extensions", "version"])
                Audit.objects.create(
                    workspace=ws,
                    action="extensions",
                    resource="workspace",
                    target=ws.pk,
                    label=ws.name,
                    changes=dict(before=before, after=after, evidence=evidence, version=ws.version),
                )
        self.stdout.write(f"{ws.pk} {ws.name} · version {ws.version} · forwarding")
        for k in ws.extensions:
            self.stdout.write(f"  {k} · {OPTIONS[k]}")
