# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve links to primary freight records without treating URL values as form data."""

from ..access import positive_id
from ..models import Consol, Container, Customer, Shipment
from ..movement import CONTAINERS
from .base import INTERNAL
from .forms import pair
from .freight import lane
from .related import SCOPES

TITLES = {
    "shipment": "单票|Shipment",
    "consol": "集运|Consolidation",
    "customer": "往来单位|Company",
    "container": "货柜|Container",
}


def summary(obj):
    if isinstance(obj, Shipment):
        values = (obj.customer_name, lane(obj), obj.hbl or obj.reference)
    elif isinstance(obj, Consol):
        values = (obj.mbl or obj.carrier, lane(obj), obj.voyage)
    elif isinstance(obj, Customer):
        values = (obj.name,)
    else:
        values = (obj.seal,)
    return " · ".join(filter(None, values))


def source(scope, key, obj):
    return {
        "key": key,
        "title": pair(TITLES[key]),
        "id": obj.pk,
        "number": obj.code if isinstance(obj, Container) else obj.number,
        "summary": summary(obj),
        "to": f"/{scope}/{obj.pk}",
    }


def compatible(source):
    job = source.get("shipment")
    if job is None:
        return True
    return (
        ("consol" not in source or source["consol"].pk == job.consol_id)
        and ("customer" not in source or source["customer"].pk == job.customer_id)
        and ("container" not in source or source["container"].shipment_id == job.pk)
    )


def space(board, field, job):
    # The same shipment can seed a single line in a multi-house planning action.
    ref = next(f for f in field.children if f.key == "shipment")
    if not ref.lookup.query(board.req, None).filter(pk=job.pk).exists():
        return {}
    if board.slug == "air-files":
        return {
            "jobs": [dict(shipment=job.pk, house=job.hbl, direct=job.direct, pieces=job.packages)]
        }
    return {
        "jobs": [{"shipment": job.pk}],
        "slots": job.quantity if job.equipment in CONTAINERS else 1,
        "suggest": not job.direct,
    }


def initial(board, cmd, records):
    values = {}
    if cmd.style == "hidden":
        return values
    for field in cmd.inputs(board, None):
        if field.readonly:
            continue
        if (
            cmd.code == "match"
            and board.slug in ("air-files", "ocean-bookings")
            and field.key == "jobs"
            and "shipment" in records
        ):
            values.update(space(board, field, records["shipment"]))
            continue
        if not field.lookup or field.key not in records:
            continue
        # A union such as customer OR agent can filter a list but cannot
        # establish the role that the party plays in a new instruction.
        if not isinstance(board.filters[field.key], str):
            continue
        value = records[field.key]
        if (
            isinstance(value, field.lookup.model)
            and field.lookup.query(board.req, None).filter(pk=value.pk).exists()
        ):
            values[field.key] = value.pk
    return values


def resolve_context(board, commands):
    if board.req.member.role not in INTERNAL:
        return None
    linked = {}
    sources = []
    invalid = False
    for scope, (model, key) in SCOPES.items():
        raw = board.req.query_params.get(key)
        mapping = board.filters.get(key)
        if not (raw and mapping):
            continue
        if isinstance(mapping, str) and not mapping.endswith("_id"):
            continue
        obj = model.objects.filter(workspace=board.ws, pk=positive_id(raw)).first()
        if obj is None:
            invalid = True
            continue
        linked[key] = obj
        sources.append(source(scope, key, obj))
    if not linked and not invalid:
        return None
    if invalid or not compatible(linked):
        return {"sources": sources, "invalid": True}
    for command in commands:
        preset = initial(board, board.commands[command["code"]], linked)
        if preset:
            command["initial"] = preset
    return {"sources": sources, "invalid": False}
