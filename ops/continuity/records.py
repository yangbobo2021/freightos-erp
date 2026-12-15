# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Make ownership and the exceptional shared tables explicit before streaming any rows."""

import re
from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management.base import CommandError
from django.db import models
from django.db.models import Q
from rest_framework.exceptions import APIException

from ops.handover.authority import describe, for_office
from ops.handover.mailbox import detail, visible
from ops.models import Role

# Sessions, login counters, temporary invitations and replay caches have no handback use.
OMIT = {"LoginAttempt", "Invitation", "ClientInvite", "ClientWrite", "Receipt", "InstanceEvent"}
# Both offices' identifiers inhabit the same rows. Only publish the operator-facing views.
SHARED = {"OfficeLink", "OfficeTransfer", "ExchangeEvent", "ExchangeFile", "ExchangeHouse"}
THROUGH = {
    "OperationEvent": ("operation", "event"),
    "ExciseReturn_moves": ("excisereturn", "excisemove"),
    "Screening_controls": ("screening", "tradecontrol"),
    "Screening_editions": ("screening", "screeninglist"),
    "CertificateVersion_catalogues": ("certificateversion", "cargoedition"),
}
SENSITIVE = re.compile(
    r"(?:token|password|secret|private_key|api_key|passcode|session|salt|credential_hash)", re.I
)


def catalog():
    tables = []
    for model in apps.get_app_config("ops").get_models(include_auto_created=True):
        name = model.__name__
        if name in OMIT or name in SHARED:
            continue
        fields = model._meta.local_fields
        if name not in THROUGH and name != "Workspace":
            owners = [
                f.name for f in fields if getattr(f.related_model, "__name__", None) == "Workspace"
            ]
            if owners != ["workspace"] or model._meta.get_field("workspace").null:
                raise CommandError(f"Review ownership for {name} before exporting.")
        if any(SENSITIVE.search(f.name) for f in fields):
            raise CommandError(f"Review reserved fields on {name} before exporting.")
        tables.append(model)
    return sorted(tables, key=lambda m: m._meta.model_name)


def metadata(f):
    data = {"type": f.get_internal_type(), "nullable": f.null}
    if f.is_relation:
        data["references"] = (
            "actor" if f.related_model == get_user_model() else f.related_model._meta.model_name
        )
    if isinstance(f, models.DecimalField):
        data.update(digits=f.max_digits, scale=f.decimal_places)
    if isinstance(f, (models.CharField, models.TextField)) and f.max_length:
        data["max_length"] = f.max_length
    return data


def organization_rows(ws, model):
    qs = model.objects.all()
    if model.__name__ == "Workspace":
        qs = qs.filter(pk=ws.pk)
    elif model.__name__ in THROUGH:
        left, right = THROUGH[model.__name__]
        qs = qs.filter(**{f"{left}__workspace_id": ws.pk})
        if qs.exclude(**{f"{right}__workspace_id": ws.pk}).exists():
            raise CommandError(f"Invalid office reference in {model.__name__}.")
    else:
        qs = qs.filter(workspace_id=ws.pk)
    fields = {
        f.attname: metadata(f)
        for f in model._meta.local_fields
        if not (model.__name__ == "Workspace" and f.name == "parent")
    }
    size = 2 if any(f["type"] == "BinaryField" for f in fields.values()) else 120
    return fields, qs.order_by("pk").values(*fields).iterator(chunk_size=size)


def links(ws):
    for link in for_office(ws).order_by("pk").iterator(chunk_size=100):
        public = describe(link, ws, lead=False)
        public.pop("code")
        yield {"id": link.pk, "record": public}


def transfers(ws):
    # Use the same two projections and content checks as the mailbox. Do not include
    # opportunities to share new milestones in the archive of historical events.
    req = SimpleNamespace(
        workspace=ws, user=SimpleNamespace(pk=None), member=SimpleNamespace(role=Role.AUDITOR)
    )
    for item in visible(ws).order_by("pk").iterator(chunk_size=24):
        try:
            record = detail(req, item, True)
        except APIException as exc:
            raise CommandError(f"Invalid office transfer {item.pk}.") from exc
        record.pop("own", None)
        if record["direction"] == "out":
            record.update(basis=item.basis, author_id=item.author_id, reviewer_id=item.reviewer_id)
        if "progress" in record:
            record["progress"].pop("options", None)
        yield {"id": item.pk, "record": record}


def datasets(ws):
    for model in catalog():
        fields, rows = organization_rows(ws, model)
        yield model._meta.model_name, fields, rows
    actors = (
        get_user_model()
        .objects.filter(Q(membership__workspace_id=ws.pk) | Q(portal_access__workspace_id=ws.pk))
        .order_by("pk")
        .values("id", "username")
        .distinct()
        .iterator(chunk_size=120)
    )
    key = {"type": "BigAutoField", "nullable": False}
    yield "actor", {"id": key, "username": {"type": "CharField", "nullable": False}}, actors
    for name, projection in (("officelink", links), ("officetransfer", transfers)):
        yield name, {"id": key, "record": {"type": "JSONField", "nullable": False}}, projection(ws)
