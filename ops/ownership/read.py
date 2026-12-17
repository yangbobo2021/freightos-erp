# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Public summaries from current office facts. Reads never create or claim work."""

from datetime import UTC
from functools import cached_property

from django.http import Http404

from .. import product
from ..foundation.roles import LEADS, SALES, STAFF
from .catalog import catalogue, model, stage_title, title, wait_label
from .ledger import earlier
from .models import DutyOffer, DutySpan
from .roster import name, roster, serving, stamp


def seconds(start, end):
    return max(0, int((end.astimezone(UTC) - start.astimezone(UTC)).total_seconds()))


def link(key, target):
    return f"/responsibilities/{key}/{target}"


def awaiting_acceptance(ws, resource, target):
    return DutyOffer.objects.filter(
        workspace=ws,
        span__workspace=ws,
        span__resource=resource,
        span__target=target,
        span__until=None,
        state="pending",
    ).exists()


def member_name(person):
    return name(person) if person else ""


def offer_info(offer, people, now, *, history=False):
    if not offer:
        return None
    recipient = people.get(offer.recipient_id)
    pending = offer.state == "pending"
    data = dict(
        id=offer.pk,
        channel="direct",
        sender=offer.sender_id,
        recipient=offer.recipient_id,
        name=member_name(recipient),
        at=offer.requested_at,
        respond_by=offer.respond_by,
        state=offer.state,
        late=(offer.decision_at or now) > offer.respond_by,
    )
    if history:
        data.update(
            sender_name=name(offer.sender),
            name=name(offer.recipient),
            reason=offer.reason,
            decided_by=offer.decision_by_id,
            decided_at=offer.decision_at,
            seconds=seconds(offer.requested_at, offer.decision_at or now),
            evidence=offer.evidence if not pending else "",
        )
    return data


def allocation_info(entry, people, now, *, history=False):
    # This source has an existing, independently authorized acknowledgement.
    end = entry.accepted_at or entry.replaced_at or entry.task.completed_at
    person = people.get(entry.member_id)
    state = (
        "accepted"
        if entry.accepted_at
        else "superseded"
        if end
        else "pending"
        if person
        else "ineligible"
    )
    data = dict(
        id=entry.pk,
        channel="team",
        sender=entry.actor_id,
        recipient=entry.member_id,
        name=member_name(person),
        at=entry.created_at,
        respond_by=entry.target_at,
        late=(end or now) > entry.target_at,
        state=state,
    )
    if history:
        data.update(
            sender_name=name(entry.actor),
            name=name(entry.member),
            reason=entry.reason,
            decided_by=entry.member_id if entry.accepted_at else None,
            decided_at=end,
            seconds=seconds(entry.created_at, end or now),
            evidence="",
        )
    return data


def escalation(people, duty, holder):
    candidates = [duty.alternate_id, duty.primary_id, *people]
    return next(
        (people[k] for k in candidates if k in people and k != holder and people[k].role in LEADS),
        people[duty.primary_id],
    )


def snapshot(span, people, duty, now, pending=None):
    person = people.get(span.owner_id)
    capacity = span.capacity
    reason = span.reason
    if not person:
        person = people[duty.primary_id]
        capacity, reason = "dispatch", "ineligible"
    deadline = earlier(span.due, span.dispatch_by, pending["respond_by"] if pending else None)
    late = now > deadline
    return dict(
        id=span.pk,
        resource=span.resource,
        target=span.target,
        member=person.pk,
        name=name(person),
        role=person.role,
        capacity=capacity,
        reason=reason,
        since=span.since,
        phase_at=span.phase_at,
        due=deadline,
        dispatch_by=span.dispatch_by,
        late=late,
        partial=span.partial,
        to=link(span.resource, span.target),
        pending=pending,
        escalation=stamp(escalation(people, duty, person.pk)) if late else None,
    )


def visible(ws, role, span):
    spec = catalogue().get(span.resource)
    if not spec or not spec.allowed(ws) or not product.has_access(ws, span.path):
        return False
    if role in LEADS:
        return True
    if role not in STAFF:
        return False
    if spec.board:
        from ..boards.base import BOARDS

        return role in BOARDS[spec.board].read
    return role in spec.roles


class Book:
    def __init__(self, ws, now, *, resources=None, targets=None):
        self.ws = ws
        self.now = now.astimezone(UTC)
        self.resources = resources
        self.targets = targets

    @cached_property
    def people(self):
        return serving(self.ws)

    @cached_property
    def duty(self):
        return roster(self.ws, self.people)

    @cached_property
    def held(self):
        rows = DutySpan.objects.filter(workspace=self.ws, until=None)
        if self.resources:
            rows = rows.filter(resource__in=self.resources)
        if self.targets is not None:
            rows = rows.filter(target__in=self.targets)
        return {(s.resource, s.target): s for s in rows}

    @cached_property
    def offers(self):
        rows = DutyOffer.objects.filter(
            workspace=self.ws, state="pending", span__workspace=self.ws, span__until=None
        )
        if self.resources:
            rows = rows.filter(span__resource__in=self.resources)
        if self.targets is not None:
            rows = rows.filter(span__target__in=self.targets)
        return {o.span_id: o for o in rows}

    @cached_property
    def assignments(self):
        entries = (
            model("taskallocation")
            .objects.filter(
                workspace=self.ws,
                accepted_at=None,
                replaced_at=None,
                task__workspace=self.ws,
                task__completed_at=None,
                member_id__in=self.people,
            )
            .select_related("task")
            .defer("basis")
        )
        if self.targets is not None:
            entries = entries.filter(task_id__in=self.targets)
        return {a.pk: a for a in entries if a.member_id == a.task.owner_id}

    def pending(self, span):
        if span.until:
            return None
        if span.allocation_id and (entry := self.assignments.get(span.allocation_id)):
            return allocation_info(entry, self.people, self.now)
        return offer_info(self.offers.get(span.pk), self.people, self.now)

    def describe(self, span):
        return snapshot(span, self.people, self.duty, self.now, self.pending(span))

    def summary(self, key, target, *, assigned=None):
        s = self.held.get((key, target))
        if s:
            return self.describe(s)
        return self.fallback(key, target, assigned=assigned)

    def accountable(self, key, target, *, assigned=None):
        """Resolve the member for grouping, with the same rule as the named badge."""
        if span := self.held.get((key, target)):
            return self.people.get(span.owner_id) or self.people[self.duty.primary_id]
        return self.people.get(assigned) or self.people[self.duty.primary_id]

    def for_work(self, task, record):
        if task:
            return self.summary("task", task.pk, assigned=task.owner_id)
        return self.summary(record._meta.model_name, record.pk)

    def fallback(self, key, target, *, assigned):
        # A derived reminder or a row imported outside the application can
        # predate the ledger. Give it a real holder but never invent elapsed time.
        person = self.people.get(assigned) or self.people[self.duty.primary_id]
        return dict(
            id=None,
            resource=key,
            target=target,
            member=person.pk,
            name=name(person),
            role=person.role,
            capacity="handle" if assigned == person.pk else "dispatch",
            reason="source" if assigned == person.pk else "unassigned",
            since=None,
            phase_at=None,
            due=None,
            dispatch_by=None,
            late=False,
            partial=True,
            to="",
            pending=None,
            escalation=None,
        )

    def enquiry(self, row, actor):
        role = actor.role
        if not row["active"]:
            return
        info = self.summary("enquiry", row["id"], assigned=row["owner"])
        if (
            role not in LEADS
            and info["member"] != actor.pk
            and (not info["pending"] or info["pending"]["recipient"] != actor.pk)
        ):
            info = dict(info, to="", pending=None)
        if role not in SALES:
            # Never use the commercial clock to reveal a private follow-up.
            info = dict(
                info,
                pending=None,
                to="",
                due=earlier(row["due"], info["dispatch_by"])
                if row["due"] or info["dispatch_by"]
                else None,
                escalation=None,
            )
            info["late"] = bool(info["due"] and self.now > info["due"])
        row["responsibility"] = info
        row["action_due"] = earlier(row["due"], info["due"]) if info["due"] or row["due"] else None

    def item(self, span):
        detail = self.describe(span)
        return dict(
            **detail,
            number=span.number,
            shipment=span.shipment,
            shipment_number=span.shipment_number,
            stage=span.stage,
            stage_label=stage_title(span.resource, span.stage),
            label=title(span.resource),
            version=span.version,
            path=span.path,
            expected=span.expected,
            source_due=span.source_due,
            target_at=span.due,
            waiting=span.waiting,
            waiting_label=wait_label(span.waiting),
            seconds=seconds(span.phase_at, self.now),
            responsible_seconds=seconds(span.since, self.now),
        )

    def permitted(self, req, span):
        if span.resource == "brief" and req.member.role not in LEADS:
            from ..application.advice import visible as plans

            if not hasattr(self, "plan_ids"):
                self.plan_ids = set(plans(req).values_list("pk", flat=True))
            if span.target not in self.plan_ids:
                return False
        if not visible(self.ws, req.member.role, span):
            return False
        if req.member.role in LEADS:
            return True
        if span.owner_id != req.member.pk:
            offer = self.pending(span)
            if not offer or offer["recipient"] != req.member.pk:
                return False
        if slug := catalogue()[span.resource].board:
            from ..boards.base import BOARDS, Board

            cls = BOARDS[slug]
            if cls.query != Board.query:
                if not hasattr(self, "board_ids"):
                    self.board_ids = {}
                if slug not in self.board_ids:
                    q = cls(req).query().filter(workspace=self.ws)
                    if self.targets is not None:
                        q = q.filter(pk__in=self.targets)
                    self.board_ids[slug] = set(q.values_list("pk", flat=True))
                return span.target in self.board_ids[slug]
        return True

    def get(self, req, resource, target):
        if resource not in catalogue():
            raise Http404
        span = (
            DutySpan.objects.filter(workspace=self.ws, resource=resource, target=target)
            .order_by("-id")
            .first()
        )
        if not span or not self.permitted(req, span):
            raise Http404
        return span


def annotate(request, model_class, rows):
    """Decorate an already authorized read. Do not change write receipts or source serializers."""
    from django.utils import timezone

    key = model_class._meta.model_name
    actor = getattr(request, "member", None)
    if not actor or actor.role not in STAFF or key not in catalogue():
        return
    keys = {r["id"] for r in rows if isinstance(r, dict) and r.get("id")}
    if not keys:
        return
    book = Book(request.workspace, timezone.now(), resources=[key], targets=keys)
    for row in rows:
        if not isinstance(row, dict) or not (span := book.held.get((key, row.get("id")))):
            continue
        if not visible(book.ws, actor.role, span):
            continue
        value = book.describe(span)
        if not book.permitted(request, span):
            value = dict(value, pending=None, to="", escalation=None)
        row["responsibility"] = value
