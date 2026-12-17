# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare semantic changes, ignoring only provisional identities and server clocks."""

from django.db import models

from ..application.history import resources
from ..facts.history import delta
from ..foundation.fingerprints import digest, native
from ..semantics.fields import scalar

# Fields on a board outside the public query vocabulary need to be safe even for a
# dispatcher. Richer details remain available behind each board's own read policy.
SUMMARY = {
    "version",
    "stage",
    "state",
    "code",
    "status",
    "occurred_on",
    "direction",
    "sequence",
    "pieces",
    "weight",
    "volume",
    "review",
    "active",
    "revision",
}
SYSTEM = {"id", "created_at", "updated_at", "number"}


def column_values(obj, fields, aliases):
    if obj is None:
        return {}
    row = {}
    for k, field in fields.items():
        if k in SYSTEM:
            continue
        value = getattr(obj, field.attname)
        if field.is_relation:
            value = aliases.get((field.related_model, value), value)
        row[k] = scalar(value)
    return row


def statement(req, command, output, record):
    """Only repeat amounts from the authorized transaction. Never assign a provisional number."""
    if not isinstance(output, dict):
        return None
    if command.kind == "tasks" and output.get("id") == record.pk:
        details = {}
        if record.shipment_id:
            job = record.shipment
            if job.workspace_id == req.workspace.pk:
                details.update(
                    shipment=job.pk, shipment_number=job.number, shipment_version=job.version
                )
        if record.owner_id:
            owner = record.owner
            if owner.workspace_id == req.workspace.pk:
                details.update(
                    owner=owner.pk,
                    owner_name=owner.user.first_name or owner.user.username,
                    owner_version=owner.version,
                )
        return details
    if not req.commercial:
        return None
    if command.kind == "quotes" or command.code == "rfqs.select":
        from ..pricing import totals

        return dict(totals=totals(record), origin=record.origin, destination=record.destination)
    if output.get("id") != record.pk or "currency" not in output:
        return None
    keys = ("direction", "party", "currency", "amount", "paid")
    if command.kind == "bills":
        keys += ("tax", "net", "variance", "balance", "items", "edition", "reference")
    elif command.kind == "charges":
        keys += ("item", "outstanding", "shipment_number")
    else:
        return None
    return {key: output[key] for key in keys if key in output}


def projection(req, journal, command, output):
    sources = {s.model: s for s in resources(req, history=False)}
    inserts = {}
    rows = []
    checks = []
    for ws, changes in journal.writes.items():
        for model, items in sorted(changes.items(), key=lambda v: v[0]._meta.model_name):
            saved = model.objects.filter(workspace_id=ws).in_bulk(items)
            counter = 0
            for pk, old in sorted(items.items()):
                row = saved.get(pk)
                if old is None:
                    if not row:
                        continue
                    counter += 1
                    inserts[model, pk] = "+" + model._meta.model_name + "." + str(counter)
                rows.append((ws, model, pk, old, row))
    results = []
    for ws, model, pk, old, new in rows:
        origin = model._meta.model_name
        source = sources.get(model)
        prior = None
        if old:
            prior = digest(
                [
                    old.pk,
                    *[
                        scalar(getattr(old, f.attname))
                        for f in model._meta.concrete_fields
                        if not isinstance(f, models.BinaryField)
                    ],
                ]
            )
        columns = (
            source.columns
            if source
            else {f.name: f for f in model._meta.fields if f.name in SUMMARY}
        )
        before = column_values(old, columns, {})
        after = column_values(new, columns, inserts)
        changes = delta(before, after)
        stable = {}
        for key, (a, b) in changes.items():
            field = columns[key]
            scheduled = key in (
                "depart_at",
                "arrive_at",
                "departed_at",
                "arrived_at",
                "target_at",
                "next_at",
                "due_at",
            ) or (key == "price_due" and old is not None)
            if b and isinstance(field, models.DateTimeField) and not scheduled:
                # The time of approval, assignment or completion is generated at commit.
                changes[key] = [a, {"at_execution": True}]
            if key not in ("source", "reference") or old:
                stable[key] = changes[key]
        if origin == "dutyoffer" and not old and new:
            stable["responsibility"] = [new.basis, new.recipient_id, new.span_id]
        if origin == "rfqfile" and not old and new:
            # The desk may not display sales routing. A changed assignment or
            # interval still invalidates the preview before the clock starts.
            stable["routing"] = digest(new.rule)
        checks.append([ws, origin, prior, bool(new), stable])
        if ws != req.workspace.pk or (not changes and old and new):
            continue
        visible = source is not None
        if not visible:
            # Hidden internal side effects influence confirmation, never leak financial rows.
            from ..semantics.catalogue import BY_MODEL

            if model in BY_MODEL:
                continue
        kind = source.kind if visible else origin
        review = None
        related_quote = command.code == "rfqs.select" and origin == "quote" and not old
        if visible and (source.kind == command.kind or related_quote) and new:
            review = statement(req, command, output, new)
            if review:
                checks.append(["statement", review])
        results.append(
            dict(
                **({"statement": review} if review else {}),
                kind=kind,
                resource=origin,
                id=pk if old else None,
                number=getattr(old, "number", None) if old else None,
                effect="create" if not old else "update" if new else "delete",
                changes=changes,
            )
        )
    if not checks:
        from rest_framework.exceptions import ValidationError

        raise ValidationError("该动作没有可核实的业务变化。")
    return native(results), digest(checks)
