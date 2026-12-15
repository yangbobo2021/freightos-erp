# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Run one bounded operation for one company. No polling scheduler."""

import json
from types import SimpleNamespace

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Exists, OuterRef
from rest_framework.exceptions import APIException

from ...application import retention
from ...continuity.gate import require_active
from ...facts.capture import TRACKED, recording
from ...facts.models import FactRevision, Original
from ...facts.originals import read_bytes
from ...models import Workspace


class Command(BaseCommand):
    help = "Verify files, baseline legacy facts, archive due items or execute previously authorized disposals."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("verify", "baseline", "archive", "dispose"))
        parser.add_argument("--workspace", type=int, required=True)
        parser.add_argument("--limit", type=int, default=500)
        parser.add_argument("--after", type=int, default=0)

    def handle(self, action, workspace, limit, after, **opts):
        if (
            limit < 1
            or limit > 10000
            or after < 0
            or not Workspace.objects.filter(pk=workspace).exists()
        ):
            raise CommandError("Check the workspace and batch boundaries.")
        if action == "baseline":
            return self.baseline(workspace, limit)
        qs = Original.objects.filter(workspace_id=workspace, pk__gt=after, disposed_at=None)
        if action == "archive":
            qs = qs.filter(archived_at=None, pending={})
        if action == "dispose":
            qs = qs.exclude(pending={})
        ids = list(qs.order_by("pk").values_list("pk", flat=True)[: limit + 1])
        completed = []
        failed = []
        for pk in ids[:limit]:
            try:
                if self.process(action, workspace, pk):
                    completed.append(pk)
            except APIException:
                failed.append(pk)
        self.stdout.write(
            json.dumps(
                dict(
                    completed=completed,
                    failed=failed,
                    next=ids[limit - 1] if len(ids) > limit else None,
                )
            )
        )
        if failed:
            raise CommandError("Archive not fully processed. Inspect the reported IDs.")

    def context(self, workspace, action):
        require_active()
        ws = Workspace.objects.select_for_update().get(pk=workspace)
        return SimpleNamespace(workspace=ws, user=None, method="HOST", path=f"evidence/{action}")

    @transaction.atomic
    def process(self, action, workspace, pk):
        req = self.context(workspace, action)
        item = Original.objects.get(workspace_id=workspace, pk=pk)
        rule = retention.policy(req.workspace)
        with recording() as log:
            if action == "verify":
                retention.check_identity(item)
                read_bytes(item)
            elif action == "archive" and retention.due(item, rule):
                retention.archive(req, item, rule, "policy")
            elif action == "dispose" and item.pending:
                retention.dispose(req, item, rule)
            else:
                return False
            log.finish(req)
        return True

    @transaction.atomic
    def baseline(self, workspace, limit):
        req = self.context(workspace, "baseline")
        recorded = 0
        with recording() as log:
            log.context = {"baseline": True}
            for model in sorted(TRACKED, key=lambda m: m._meta.model_name):
                seen = FactRevision.objects.filter(
                    workspace_id=workspace, resource=model._meta.model_name, target=OuterRef("pk")
                )
                qs = model.objects.filter(workspace_id=workspace).filter(~Exists(seen))
                ids = qs.order_by("pk").values_list("pk", flat=True)[: limit - recorded]
                for pk in ids:
                    log.inserted(model(pk=pk, workspace_id=workspace))
                    recorded += 1
                if recorded == limit:
                    break
            log.finish(req)
        return json.dumps({"recorded": recorded, "full": recorded == limit})
