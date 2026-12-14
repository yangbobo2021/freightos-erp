# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Checks for a forwarder that also operates physical assets or files entries itself.

A dormant module can still have unsettled commitments. Its records remain authoritative.
"""

from rest_framework.exceptions import ValidationError

from .product import tracked


def container(ws, box, code=None, *, road=True):
    if road and tracked(ws, "road"):
        from .road.cartage import protect_box

        protect_box(box)
    if tracked(ws, "rail"):
        from .rail.guards import protect_box

        protect_box(box)
    if tracked(ws, "river"):
        from .river import guards

        guards.protect_box(box)
        if code:
            guards.protect_empty(ws, code)


def empty(ws, code):
    if tracked(ws, "river"):
        from .river.guards import protect_empty

        protect_empty(ws, code)


def shipment(job, attrs):
    if not job:
        return
    ws = job.workspace
    if tracked(ws, "supply"):
        from .supply.dispatch import guard_job

        guard_job(job, attrs)
    if tracked(ws, "road"):
        from .road import cartage

        cartage.guard_shipment(job, attrs)
    if tracked(ws, "rail"):
        from .rail import guards as rail

        rail.protect(job, attrs)
    if tracked(ws, "river"):
        from .river import guards as river

        river.protect(job, attrs)
    if tracked(ws, "customs"):
        from .bonded import service as bonded

        bonded.guard_job(job, attrs)
    if tracked(ws, "stock"):
        from .fulfilment import service as outward
        from .warehouse import incoming

        incoming.guard_job(job, attrs)
        outward.guard_job(job, attrs)


def undelivered(job):
    # Such commitments currently require a physical receipt. Do not mark them
    # delivered or cancel the underlying stock movement with a forwarding exception.
    ws = job.workspace
    if (tracked(ws, "supply") and job.order_batches.exclude(state="void").exists()) or (
        tracked(ws, "stock") and job.releases.exclude(state="void").exists()
    ):
        raise ValidationError("本票仍关联发运批次或出库指令，请先核实关联业务的处置。")


def guard_step(job, target, day):
    ws = job.workspace
    if tracked(ws, "supply"):
        from .supply import dispatch

        dispatch.guard_step(job, target, day)
    if tracked(ws, "road"):
        from .road import cartage

        cartage.guard_step(job, target, day)
    if tracked(ws, "rail"):
        from .rail import guards as rail

        rail.guard_step(job, target, day)
    if tracked(ws, "river"):
        from .river import guards as river

        river.guard_step(job, target, day)
    if tracked(ws, "customs"):
        from .bonded import service as bonded
        from .entries import guards as declarations
        from .excise import service as excise
        from .transit import process as transit

        declarations.guard_step(job, target, day)
        bonded.guard_step(job, target)
        transit.guard_step(job, target, day)
        excise.guard_step(job, target, day)
    if tracked(ws, "stock"):
        from .fulfilment import service as outward
        from .warehouse import incoming

        incoming.guard_step(job, target)
        outward.guard_step(job, target, day)


def milestone(request, job, target, day, evidence):
    if tracked(request.workspace, "supply"):
        from .supply.dispatch import on_milestone

        on_milestone(request, job, target, evidence)
    if tracked(request.workspace, "stock"):
        from .fulfilment.shipping import milestone as update

        update(request, job, target, day, evidence)


def protect_document(doc):
    ws = doc.workspace
    if tracked(ws, "rail"):
        from .rail.notes import protect

        protect(doc)
    if tracked(ws, "customs") and doc.duty_notices.filter(state="issued").exists():
        raise ValidationError("已办理税单的凭据不能修改，请先按原税单处理更正。")


def on_document(request, doc):
    if tracked(request.workspace, "customs"):
        from .entries import impact

        impact.on_document(request, doc)


def uncommitted(job):
    if tracked(job.workspace, "rail"):
        from .rail.guards import uncommitted as free

        free(job)
    if tracked(job.workspace, "river"):
        from .river.guards import uncommitted as free

        free(job)


def cargo(job):
    ws = job.workspace
    if tracked(ws, "road") and job.cartage.exclude(state="void").exists():
        raise ValidationError("该票已有关联陆侧委托，请先核对提送安排。")
    if (
        tracked(ws, "stock")
        and job.releases.filter(state__in=("ready", "sent", "delivered")).exists()
    ):
        raise ValidationError("仓库已复核放行，货物资料不能直接修改。")
    if tracked(ws, "supply") and job.order_batches.exclude(state="void").exists():
        raise ValidationError("请从订单批次核对实装货物。")
    if tracked(ws, "customs"):
        from .bonded.service import originals

        if originals(job).exists():
            raise ValidationError("货项已有监管入区记录。")


def transit_gate(job, kind, when):
    if tracked(job.workspace, "customs"):
        from .transit.process import guard

        guard(job, kind, when)


def customs_release(job, flow=None, at=None, *, before_load=False):
    if not before_load:
        from .brokerage.guards import check_movement

        check_movement(job, flow, at)
    if tracked(job.workspace, "customs"):
        from .entries.guards import guard

        guard(job, flow, at)


def pending_transmissions():
    """A host pause also has to wait for an optional in-flight government exchange."""
    from .models import Workspace

    active = [
        w.id
        for w in Workspace.objects.only("extensions", "retained_extensions")
        if tracked(w, "customs")
    ]
    if not active:
        return 0
    from .cds.models import CDSNotice, CDSTransmission

    return (
        CDSTransmission.objects.filter(workspace_id__in=active, state="sending").count()
        + CDSNotice.objects.filter(workspace_id__in=active, state="fetching").count()
    )
