# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Serialize physical document numbers and legacy source references per office."""

from itertools import batched

from ..access import Conflict
from ..billing.identity import identity
from .models import OpeningClaim

PERSIST = ("job", "master")


def guard(serializer, data, kind):
    code = data.get(kind)
    if not code or serializer.instance and getattr(serializer.instance, kind) == code:
        return
    request = serializer.context["request"]
    query = OpeningClaim.objects.filter(
        workspace=request.workspace,
        kind=kind,
        active=True,
        reference_digest=identity(kind, "", code),
    )
    if own := serializer.context.get("opening"):
        query = query.exclude(batch=own)
    if query.exists():
        raise Conflict("该编号已用于待复核的在办业务交接，请先核对原件。")


def keys(batch):
    def claim(tab, row, kind, number):
        system = batch.system if kind in PERSIST else ""
        return tab, row, kind, identity(kind, system, number)

    masters = set()
    for item in batch.rows:
        yield claim("jobs", item["row"], "job", item["external"])
        if item.get("hbl"):
            yield claim("jobs", item["row"], "hbl", item["hbl"])
        for box in item["boxes"]:
            yield claim("boxes", box["row"], "code", box["code"])
        master = item.get("master")
        if master and master["row"] not in masters:
            masters.add(master["row"])
            yield claim("masters", master["row"], "master", master["master"])
            if master.get("mbl"):
                yield claim("masters", master["row"], "mbl", master["mbl"])


def existing(workspace, kind, system, refs, own):
    query = OpeningClaim.objects.filter(workspace=workspace, kind=kind, active=True)
    if own:
        query = query.exclude(batch=own)
    ids = {identity(kind, system, s) for s in refs}
    return {
        key
        for group in batched(ids, 400)
        for key in query.filter(reference_digest__in=group).values_list(
            "reference_digest", flat=True
        )
    }


def reserve(request, batch):
    OpeningClaim.objects.bulk_create(
        [
            OpeningClaim(
                workspace=request.workspace,
                batch=batch,
                sheet=sheet,
                row=row,
                kind=kind,
                reference_digest=reference_digest,
            )
            for sheet, row, kind, reference_digest in keys(batch)
        ],
        batch_size=100,
    )


def release(request, batch):
    batch.claims.filter(workspace=request.workspace, active=True).update(active=False)


def verify(request, batch):
    claims = batch.claims.filter(workspace=request.workspace, active=True)
    if set(claims.values_list("sheet", "row", "kind", "reference_digest")) != set(keys(batch)):
        raise Conflict("原记录或占用的单证编号已变化，请退回并核实。")
    claims.exclude(kind__in=PERSIST).update(active=False)
