# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Collect a net before/after image inside the workspace write transaction."""

import json
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, connection, models
from django.db.models import OuterRef, Subquery
from django.db.models.signals import post_save, pre_delete, pre_save
from django.utils import timezone

from ..foundation.models import Audit
from ..foundation.tracking import active_write
from .models import FactRevision, Operation, OperationEvent
from .originals import retain
from .seals import event_seal, operation_seal, revision_seal

TRACKED = set()
OBSERVED = set()
PROJECTIONS = []


def subscribe(models, projector):
    """Participants see net source changes before commit, including bulk updates.

    Auxiliary sources do not become general-purpose document history. A
    savepoint used only for preview never calls finish().
    """
    for cls in models - TRACKED - OBSERVED:
        pre_save.connect(saving, sender=cls)
        post_save.connect(saved, sender=cls)
        pre_delete.connect(deleting, sender=cls)
    OBSERVED.update(models)
    if projector not in PROJECTIONS:
        PROJECTIONS.append(projector)


def saving(sender, instance, raw=False, **kwargs):
    journal = active_write.get()
    if not journal or raw or not instance.pk or journal.contains(instance):
        return
    # Before values come from the database. A partial serializer can hold stale fields.
    if previous := sender.objects.filter(pk=instance.pk).first():
        journal.previous(previous)


def deleting(sender, instance, **kwargs):
    if journal := active_write.get():
        journal.previous(instance)


def saved(sender, instance, created, raw=False, **kwargs):
    if created and not raw and (journal := active_write.get()):
        journal.inserted(instance)


def install(models):
    for model in models - TRACKED:
        pre_save.connect(saving, sender=model)
        post_save.connect(saved, sender=model)
        pre_delete.connect(deleting, sender=model)
    post_save.connect(saved, sender=Audit)
    TRACKED.update(models)


def image(item, actor):
    if not item:
        return None
    row = {}
    for field in item._meta.concrete_fields:
        if field.name == "workspace":
            continue
        value = getattr(item, field.attname)
        if value is not None and isinstance(field, models.BinaryField):
            value = retain(item, field, actor, value)
        row[field.name] = value.isoformat() if isinstance(value, datetime) else value
    return json.loads(json.dumps(row, cls=DjangoJSONEncoder, allow_nan=False))


def describe_authority(request):
    member = getattr(request, "member", None)
    if member:
        return dict(
            workspace=member.workspace_id,
            member=member.pk,
            role=member.role,
            version=member.version,
        )
    if grant := getattr(request, "portal", None):
        return dict(
            workspace=grant.workspace_id, portal=grant.pk, role="portal", version=grant.version
        )
    return dict(role="system")


def basis(events):
    for event in events:
        for key in ("reason", "note", "evidence", "resolution", "decision"):
            value = event.changes.get(key)
            if value and isinstance(value, str):
                return value[:2000]
    return ""


def heads(ws, resource, ids):
    source = FactRevision.objects.filter(workspace_id=ws, resource=resource)
    latest = source.filter(target=OuterRef("target")).order_by("-ordinal")
    return {
        r.target: r
        for r in source.filter(target__in=ids, pk=Subquery(latest.values("pk")[:1])).select_related(
            "operation"
        )
    }


def append_rows(operation, model, items, rows):
    workspace = operation.workspace_id
    kind = model._meta.model_name
    previous = heads(workspace, kind, items)
    now = model.objects.filter(workspace_id=workspace).in_bulk(items)
    for pk, old in items.items():
        current = now.get(pk)
        before = image(old, operation.actor)
        after = image(current, operation.actor)
        if before == after:
            continue
        prior = previous.get(pk)
        if prior and (
            prior.seal != revision_seal(prior)
            or prior.operation.seal != operation_seal(prior.operation)
        ):
            raise IntegrityError("Evidence sequence failed verification.")
        row = FactRevision(
            workspace_id=workspace,
            operation=operation,
            resource=kind,
            target=pk,
            before=before,
            after=after,
            previous=prior.seal if prior else "",
            ordinal=prior.ordinal + 1 if prior else 1,
        )
        row.seal = revision_seal(row)
        rows.append(row)


class Journal:
    def __init__(self):
        self.writes = defaultdict(lambda: defaultdict(dict))
        self.observed = defaultdict(lambda: defaultdict(dict))
        self.events = defaultdict(list)
        self.context = {}
        self.uid = uuid4()
        self.reason = ""

    def tracks(self, model):
        return model in TRACKED or model in OBSERVED or model is Audit

    def bucket(self, item):
        destination = self.writes if type(item) in TRACKED else self.observed
        return destination[item.workspace_id][type(item)]

    def contains(self, item):
        return item.pk in self.bucket(item)

    def previous(self, item):
        self.bucket(item).setdefault(item.pk, item)

    def inserted(self, item):
        if item.pk is None:
            raise IntegrityError("Missing record key.")
        if isinstance(item, Audit):
            self.events[item.workspace_id].append(item.pk)
        else:
            self.bucket(item).setdefault(item.pk, None)

    def finish(self, request):
        if not connection.in_atomic_block:
            raise IntegrityError("Evidence requires a transaction.")
        main = None
        for ws in sorted(self.writes.keys() | self.events.keys() | self.observed.keys()):
            events = list(
                Audit.objects.filter(workspace_id=ws, pk__in=self.events[ws])
                .exclude(action__in=("model_request", "model_result"))
                .order_by("pk")
            )
            models = self.writes.get(ws, {})
            changes = {**self.observed.get(ws, {}), **models}
            if not changes and not events:
                continue
            local = request.workspace.pk == ws
            operation = Operation(
                uid=self.uid if local else uuid4(),
                workspace_id=ws,
                actor=request.user,
                username=request.user.get_username() if request.user else "",
                authority=describe_authority(request),
                source=(request.method + " " + request.path)[:300],
                reasoning=(self.reason if local else "") or basis(events),
                context=self.context if local else {},
                events=[
                    dict(
                        id=e.pk,
                        resource=e.resource,
                        target=e.target,
                        action=e.action,
                        hash=event_seal(e),
                    )
                    for e in events
                ],
                happened_at=timezone.now(),
            )
            derived = False
            for callback in PROJECTIONS:
                if callback(request, operation, changes, events):
                    derived = True
            operation.seal = operation_seal(operation)
            rows = []
            for model, items in models.items():
                append_rows(operation, model, items, rows)
            if not rows and not events and not derived:
                continue
            operation.save()
            OperationEvent.objects.bulk_create(
                [OperationEvent(operation=operation, event=e) for e in events]
            )
            FactRevision.objects.bulk_create(rows, batch_size=200)
            if local:
                main = operation
        return main


@contextmanager
def recording():
    journal = Journal()
    token = active_write.set(journal)
    try:
        yield journal
    finally:
        active_write.reset(token)


@contextmanager
def host_write(request, path):
    """Bind one already-authorized local step. Keep network I/O outside the transaction."""
    if not connection.in_atomic_block:
        raise IntegrityError("A host operation requires an atomic business write.")
    with timezone.override(request.workspace.time_zone):
        if active_write.get() is not None:
            yield
            return
        context = SimpleNamespace(
            workspace=request.workspace,
            user=request.user,
            member=request.member,
            method="HOST",
            path=path,
        )
        with recording() as journal:
            yield
            journal.finish(context)
