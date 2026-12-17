# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Determine who can own an operation. The source continues to authorize each command."""

import re
from collections import defaultdict
from dataclasses import dataclass

from django.db.models import Prefetch

from .. import product
from ..access import STAFF
from ..boards.base import BOARDS

TYPES = {
    "event": "节点规则|Milestone",
    "exception": "异常跟进|Exceptions",
    "intake": "收件跟进|Enquiry",
    "manual": "人工任务|Manual",
    "air": "空运任务|Air",
    "sea": "海运任务|Ocean",
    "docs": "交单与证明|Documents",
    "border": "预报与核查|Filing and review",
    "carrier": "外包委托|Carrier orders",
    "hub": "中转任务|Transfers",
    "care": "客户服务|Customer service",
    "other": "其他业务|Other",
}


def group(t):
    if t.work_link.startswith("/work/"):
        slug = t.work_link.split("/")[2]
        if slug == "carrier-orders":
            return "carrier"
        if slug in ("service-cases", "dispatch-notices", "client-bookings"):
            return "care"
        if slug.startswith("air-"):
            return "air"
        if slug == "container-fees" or slug.startswith(("sea-", "ocean-")):
            return "sea"
        if slug in ("certificates", "dossiers", "client-papers", "packing-plans"):
            return "docs"
        if slug in ("screenings", "advance-reports", "broker-cases"):
            return "border"
        if slug.startswith("hub-"):
            return "hub"
        return "other"
    return (
        "manual"
        if not t.source
        else "event"
        if t.source.startswith("rule-")
        else "intake"
        if t.source.startswith("brief-")
        else "exception"
        if t.source.startswith(("issue-", "sailing-"))
        else "other"
    )


def in_scope(team, t):
    if team.types and group(t) not in team.types:
        return False
    job = t.shipment
    for key in ["mode", "direction", "category"]:
        choices = getattr(team, "categories" if key == "category" else key + "s")
        if not choices:
            continue
        value = getattr(job, key, None)
        if not value and key == "mode" and group(t) in ("air", "sea"):
            value = {"air": "air", "sea": "ocean"}[group(t)]
        if value not in choices:
            return False
    return True


@dataclass(frozen=True)
class Eligibility:
    roles: tuple = ()
    blocked: tuple = ()
    operation: str = ""
    version: int = 0

    def exclusion(self, member):
        if not member.active or not member.user.is_active:
            return "inactive"
        if member.role not in self.roles:
            return "role"
        if member.pk in self.blocked:
            return "author"
        return ""


REVIEW_CHILDREN = {
    "broker-cases": "releases",
    "container-fees": "disputes",
    "carrier-orders": "prices",
    "dispatch-notices": "editions",
    "service-cases": "plans",
    "ocean-bills": "instructions",
    "sea-units": "masses",
    "certificates": "versions",
    "dossiers": "history",
    "screenings": "matches",
}


def _related(obj, name, **criteria):
    if not hasattr(obj, "_eligible_rows"):
        return getattr(obj, name).filter(**criteria).first()
    return next(
        (
            child
            for child in obj._eligible_rows
            if all(getattr(child, field) == value for field, value in criteria.items())
        ),
        None,
    )


def disqualified(ws, tasks, roles):
    """Check already assigned core work against its next command in bounded batches.

    A pause on new assignments does not remove existing obligations. The
    source has the final decision, including on tasks outside desk routing.
    """
    targets = defaultdict(lambda: defaultdict(list))
    for t in tasks:
        if not t.owner_id or not t.managed:
            continue
        matched = TARGET.fullmatch(t.work_link)
        if not matched or matched[1] not in product.BASE or matched[1] not in BOARDS:
            continue
        targets[matched[1]][int(matched[2])].append(t)
    for slug, slots in targets.items():
        board = BOARDS[slug]
        qs = board.model.objects.filter(workspace=ws, pk__in=slots)
        if slug == "carrier-orders":
            qs = qs.select_related("shipment")
        if rel := REVIEW_CHILDREN.get(slug):
            qs = qs.prefetch_related(Prefetch(rel, to_attr="_eligible_rows"))
        for obj in qs:
            for task in slots[obj.pk]:
                check = next_step(task, board, obj)
                if check.roles and (
                    task.owner_id in check.blocked or roles.get(task.owner_id) not in check.roles
                ):
                    yield task.pk, task.owner_id


TARGET = re.compile(r"/work/([a-z0-9-]+)/([1-9][0-9]{0,17})")


def requirements(task):
    if not task.managed:
        return Eligibility(STAFF)
    matched = TARGET.fullmatch(task.work_link)
    if not matched or matched[1] not in product.BASE:
        return Eligibility()
    board = BOARDS.get(matched[1])
    if not board:
        return Eligibility()
    obj = board.model.objects.filter(workspace_id=task.workspace_id, pk=matched[2]).first()
    if not obj:
        return Eligibility()
    return next_step(task, board, obj)


def next_step(task, board, obj):
    """Resolve action rights. A record-only review has no reminder-specific source."""
    slug = board.slug

    def need(code, *blocked):
        command = board.commands.get(code)
        if not command:
            return Eligibility()
        roles = tuple(r for r in command.roles or board.write if r in STAFF and r in board.read)
        return Eligibility(roles, tuple(sorted({n for n in blocked if n})), code, obj.version)

    if slug == "container-fees":
        from ..dwell.followup import CHECK, CLAIM, VERIFY

        if task.source == CLAIM and obj.state == "disputed":
            claim = _related(obj, "disputes", answered=None)
            return need("resolve", claim.actor_id) if claim else Eligibility()
        if obj.state == "approved":
            if task.source == CHECK:
                return need("inspect")
            if task.source == VERIFY:
                from ..dwell.models import PortInvoice

                row = PortInvoice.objects.filter(
                    calculation__assessment=obj, calculation__revision=obj.revision
                ).first()
                return need("post", row.actor_id) if row and not row.held else Eligibility()
        return Eligibility()
    if slug == "broker-cases":
        if obj.state == "review":
            notice = _related(obj, "releases", revision=obj.revision)
            return need("review", notice.author_id) if notice else Eligibility()
        return need(
            {"hold": "resume", "lodged": "release", "released": "apply"}.get(obj.state, "lodge")
        )
    if slug == "carrier-orders":
        from ..carriage.costs import PRICE_OPEN, SOURCE, current
        from ..carriage.service import next_action

        if task.source == SOURCE:
            p = (
                next((r for r in obj._eligible_rows if r.state in PRICE_OPEN), None)
                if hasattr(obj, "_eligible_rows")
                else current(obj)
            )
            if not p:
                return Eligibility()
            if p.state == "review":
                return need("review-cost", p.author_id)
            return need("check-cost") if p.state == "approved" else Eligibility()

        return need(next_action(obj))
    if slug == "client-bookings":
        if obj.state == "change":
            return need("decline")
        return (
            need("convert" if obj.release_id else "accept")
            if obj.state == "submitted"
            else Eligibility()
        )
    if slug == "packing-plans":
        return (
            need("review")
            if obj.state == "submitted"
            else need("void")
            if obj.state == "change"
            else Eligibility()
        )
    if slug == "client-papers":
        if obj.state in ("requested", "change"):
            return Eligibility(roles=board.write, version=obj.version)
        return need("receive") if obj.state == "received" else Eligibility()
    if slug == "dispatch-notices":
        if obj.state == "review":
            notice = _related(obj, "editions", revision=obj.revision)
            return need("review", notice.author_id) if notice else Eligibility()
        return need({"ready": "send", "change": "replan", "sent": "answer"}.get(obj.state))
    if slug == "service-cases":
        if obj.state == "review":
            plan = _related(obj, "plans", revision=obj.revision)
            return need("review", plan.author_id) if plan else Eligibility()
        if obj.portal_id:
            if obj.state == "filing":
                return need("file-check")
            if obj.state == "ready":
                return need("publish")
            if obj.state == "confirming":
                return need("verify", obj.delivered_by_id if obj.kind == "extra" else None)
            if obj.state in ("delivered", "waiting", "sent"):
                return need("share")
        if obj.state == "delivered":
            return need("finish", obj.delivered_by_id if obj.kind == "extra" else None)
        if obj.state == "new" and obj.kind == "extra":
            return need("pricing" if obj.shipment_id else "bind")
        return need(
            {
                "waiting": "reply",
                "pricing": "price",
                "ready": "send",
                "sent": "answer",
                "working": "deliver",
            }.get(obj.state, "start")
        )
    if slug == "ocean-bookings":
        return need(
            "reconcile"
            if obj.state == "confirmed"
            else "request"
            if obj.state == "change"
            else "reply"
        )
    if slug == "ocean-bills":
        if obj.state == "sent":
            version = _related(obj, "instructions", revision=obj.revision)
            return need("review", version.author_id) if version else Eligibility()
        return need(
            {"approved": "issue", "issued": "surrender", "surrendered": "release"}.get(
                obj.state, "send"
            )
        )
    if slug == "sea-claims":
        return need("resolve")
    if slug == "sea-units":
        if task.source == "vgm-review":
            mass = _related(obj, "masses", status="review")
            return need("review-mass", mass.by_id) if mass else Eligibility()
        if task.source == "unpack":
            from ..sea.collection import pending

            if obj.state == "landed":
                return need("out")
            return need("custody" if pending(obj) else "receive")
        return need(
            {
                "vgm-documents": "mass",
                "vgm-recipients": "mass-receipts",
                "return": "return",
                "transfer-receipt": "custody",
                "discharge": "land",
            }.get(task.source, "")
        )
    if slug == "air-declarations":
        if obj.state == "review":
            return need("review", obj.prepared_id)
        return need(
            {"ready": "send", "sent": "reply", "invalid": "cancel", "returned": "cancel"}.get(
                obj.state, ""
            )
        )
    if slug == "air-incidents":
        return need({"offload": "match", "short": "recover"}.get(obj.kind, "resolve"))
    if slug == "air-bookings":
        return need("check")
    if slug == "hub-plans":
        return need("recount" if task.source == "tally" else "change")
    if slug == "certificates":
        if obj.kind == "declaration":
            if obj.state in ("draft", "change"):
                return need("draft-declaration")
            if obj.state == "recheck":
                return need("withdraw")
        if obj.state in ("review", "received"):
            item = _related(obj, "versions")
            if not item:
                return Eligibility()
            return (
                need("review", item.author_id)
                if obj.state == "review"
                else need("confirm", item.recorded_by_id)
            )
        return need({"ready": "file", "sent": "reply"}.get(obj.state, "prepare"))
    if slug == "dossiers":
        if obj.state == "review":
            item = _related(obj, "history")
            return need("review", item.author_id) if item else Eligibility()
        return need({"ready": "send", "sent": "receive"}.get(obj.state, "supply"))
    if slug == "advance-reports":
        if obj.state not in ("review", "draft") and task.source == "advance-change":
            return need("amend")
        if obj.state == "review":
            return need("review", obj.editor_id)
        return need(
            {
                "accepted": "confirm",
                "refused": "amend",
                "draft": "details",
                "change": "details",
            }.get(obj.state, "event")
        )
    if slug == "screenings":
        if obj.state == "submitted":
            return need(
                "review",
                obj.author_id,
                obj.submitter_id,
                *(
                    [m.actor_id for m in obj._eligible_rows]
                    if hasattr(obj, "_eligible_rows")
                    else obj.matches.values_list("actor_id", flat=True)
                ),
            )
        if obj.state == "blocked":
            return need("reopen", obj.reviewer_id)
        return need("submit")
    return Eligibility()
