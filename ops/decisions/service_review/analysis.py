# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Match upstream evidence, open specialist work and the normal per-shipment advice."""

from collections import defaultdict

from django.core.signing import Signer

from ...access import Conflict
from ...followups import selected_issue
from ...models import Membership, Stage, Task
from ...product import tasks
from ..engine import build, digest, native
from ..intake import validate_payload
from .selection import select

# Order matters when one missing departure also leaves an arrival unverified.
ACTIONS = {
    "missing_dep": ("air-proof", "departure", "booking"),
    "missing_arr": ("air-proof", "arrival", "departure", "booking"),
    "no_plan": ("booking",),
    "pending_plan": ("booking",),
    "awaiting": ("short-delivery", "release", "pod"),
    "missing_kg": ("cargo",),
    "missing_pieces": ("cargo",),
    "missing_cbm": ("cargo",),
}


def existing_work(ws, candidates):
    query = Task.objects.filter(
        workspace=ws, shipment_id__in=[c.shipment for c in candidates], completed_at=None
    ).select_related("owner__user")
    grouped = defaultdict(list)
    for t in tasks(ws, query).order_by("pk"):
        grouped[t.shipment_id].append(t)
    return grouped


def ongoing(assigned, code, choice):
    if choice and choice["task"]:
        return next((t for t in assigned if t.pk == choice["task"]), None)
    if code in ("pending_plan", "no_plan", "missing_dep", "missing_arr"):
        for t in assigned:
            if t.source.startswith(("flight-", "sailing-")) or t.source in (
                "sea-change",
                "sea-response",
            ):
                return t
    if code == "awaiting":
        for t in assigned:
            if t.managed and t.source in ("broker-contact", "carrier-handoff"):
                return t
    return None


def job_plan(req, data, candidate, context):
    en = data["lang"] == "en"
    origin = native(
        dict(
            scope=data["scope"],
            digest=data["digest"],
            page=data["page"],
            report_day=candidate.report_day,
            labels=context["labels"],
            segment=context["segment"],
            flags=candidate.flags,
            reference=candidate.reference,
            age=candidate.age,
            codes=ACTIONS[candidate.flags[0]],
            selected=context["selected"],
            count=context["count"],
            today=context["today"],
            time_zone=context["time_zone"],
        )
    )
    text = (
        ("Review a shipment from operating analysis" if en else "从运营分析核对单票跟进")
        + " · "
        + candidate.number
    )
    inputs = validate_payload(dict(shipment=candidate.shipment, lang=data["lang"], text=text))
    inputs["followup_origin"] = origin
    plan = build(req, inputs, req.member, priced=False)
    if plan["shipment"].number != candidate.number:
        raise Conflict()
    return plan


def last_contacts(ws, candidates):
    contacts = Task.objects.filter(
        workspace=ws,
        shipment_id__in=[c.shipment for c in candidates],
        completed_at__isnull=False,
        source__startswith="issue-",
    ).exclude(originating_brief__state="withdrawn")
    latest = {}
    for t in (
        tasks(ws, contacts)
        .only("number", "pk", "shipment_id", "source", "completed_at")
        .order_by("-completed_at", "-pk")
        .iterator()
    ):
        latest.setdefault(
            (t.shipment_id, t.source), dict(id=t.pk, number=t.number, completed=t.completed_at)
        )
    return latest


def inspect(req, plan, people, assigned, recent):
    brief = plan["brief"]
    job = plan["shipment"]
    origin = plan["inputs"]["followup_origin"]
    choice = selected_issue(brief["actions"], origin["codes"])
    task = ongoing(assigned, origin["flags"][0], choice)
    owner_id = task.owner_id if task else brief["source"]["owner"] or req.member.pk
    owner = people.get(owner_id)
    state = "review"
    if job.stage in Stage.terminal():
        state = "ended"
    elif task:
        state = "assigned"
    elif owner and choice and choice["recommended"] and not choice["task"]:
        state = "ready"
    action = None
    if state == "ready":
        action = {k: choice[k] for k in ("code", "key", "title", "priority", "notes", "due_on")}
    row = dict(
        shipment=job.pk,
        number=job.number,
        stage=job.stage,
        mode=job.mode,
        direction=job.direction,
        origin=job.origin,
        destination=job.destination,
        house=job.hbl,
        customer=job.customer_name,
        master=job.consol.number if job.consol_id else "",
        carrier=job.consol.carrier if job.consol_id else "",
        owner=owner.user.get_username() if owner else "",
        owner_id=owner_id,
        owner_version=owner.version if owner else None,
        fallback=not task and not brief["source"]["owner"],
        flags=origin["flags"],
        date=origin["report_day"],
        reference=origin["reference"],
        age=origin["age"],
        state=state,
        previous=recent.get((job.pk, "issue-" + choice["code"])) if choice else None,
        performance=brief["performance"],
        task=dict(
            id=task.pk,
            number=task.number,
            version=task.version,
            title=task.title,
            due_on=task.due_on,
            managed=task.managed,
            source=task.source,
        )
        if task
        else None,
        action=action,
    )
    return row


def analyze(req, data):
    summary, candidates = select(req, data)
    assigned = existing_work(req.workspace, candidates)
    recent = last_contacts(req.workspace, candidates)
    plans = [job_plan(req, data, c, summary) for c in candidates]
    owners = {p["brief"]["source"]["owner"] for p in plans}
    owners.update(t.owner_id for group in assigned.values() for t in group)
    owners.add(req.member.pk)
    people = (
        Membership.objects.filter(workspace=req.workspace, active=True, user__is_active=True)
        .select_related("user")
        .in_bulk(owners)
    )
    rows = []
    proposals = {}
    for plan in plans:
        pk = plan["shipment"].pk
        row = inspect(req, plan, people, assigned[pk], recent)
        rows.append(row)
        if row["action"]:
            proposals[pk] = dict(plan=plan, key=row["action"]["key"], owner=row["owner_id"])
    preview = native(dict(**summary, rows=rows, actionable=len(proposals)))
    token = digest(
        [
            req.workspace.pk,
            req.workspace.version,
            req.member.pk,
            req.member.version,
            req.member.role,
            data["scope"],
            data["digest"],
            data["lang"],
            preview,
            [plan["signature"] for plan in plans],
        ]
    )
    preview["ticket"] = (
        Signer(salt="portfold.performance.followups").signature(token) if proposals else ""
    )
    return preview, proposals
