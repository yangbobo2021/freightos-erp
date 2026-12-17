# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve a named duty lead without assigning commercial or approval authority."""

from collections import Counter
from dataclasses import dataclass

from django.db import IntegrityError
from django.utils import timezone

from ..foundation.models import Membership, Role
from ..foundation.roles import LEADS, STAFF
from .models import DutyRoster


def name(person):
    if hasattr(person, "duty_identity"):
        return person.duty_identity
    return (person.user.first_name.strip() or person.user.get_username())[:160]


def serving(ws):
    people = {
        p.pk: p
        for p in Membership.objects.filter(
            workspace=ws, active=True, user__is_active=True, role__in=STAFF
        )
        .select_related("user")
        .order_by("pk")
    }
    repeated = Counter(name(m).casefold() for m in people.values())
    for m in people.values():
        if repeated[name(m).casefold()] > 1:
            m.duty_identity = f"{name(m)[:130]} · #{m.pk}"
    return people


def leads(people):
    return sorted(
        (p for p in people.values() if p.role in LEADS), key=lambda p: (p.role != Role.ADMIN, p.pk)
    )


def roster(ws, people, *, save=False):
    duty = DutyRoster.objects.filter(workspace=ws).first()
    eligible = [p.pk for p in leads(people)]
    if not eligible:
        raise IntegrityError(
            "At least one active administrator or manager must hold the dispatch duty."
        )
    if not duty:
        duty = DutyRoster(
            workspace=ws,
            primary_id=eligible[0],
            alternate_id=eligible[1] if len(eligible) > 1 else None,
            version=1 if save else 0,
        )
        if save:
            duty.save()
    elif duty.primary_id not in eligible or duty.alternate_id and duty.alternate_id not in eligible:
        main = next((i for i in (duty.primary_id, duty.alternate_id) if i in eligible), eligible[0])
        duty.primary_id = main
        duty.alternate_id = next((i for i in eligible if i != main), None)
        if save:
            duty.version += 1
            duty.save()
    return duty


@dataclass(frozen=True)
class Holder:
    person: Membership
    capacity: str
    reason: str


def resolve(work, people, duty, previous=None):
    """A dispatch obligation is never evidence of an assignment or review."""
    if work.review:
        # Picking the reviewer never waives segregation. Source command rechecks it.
        order = sorted(
            people.values(),
            key=lambda p: (p.pk != duty.primary_id, p.pk != duty.alternate_id, p.pk),
        )
        if (
            previous
            and previous.capacity == "review"
            and work.permits(people.get(previous.owner_id))
        ):
            return Holder(people[previous.owner_id], "review", previous.reason)
        if reviewer := next((p for p in order if work.permits(p)), None):
            return Holder(reviewer, "review", "review")
        return Holder(people[duty.primary_id], "dispatch", "review_gap")
    if (
        previous
        and previous.capacity == "handle"
        and previous.reason == "accepted"
        and not work.source_bound
        and work.permits(people.get(previous.owner_id))
    ):
        return Holder(people[previous.owner_id], "handle", "accepted")
    if work.permits(person := people.get(work.member)):
        return Holder(person, "handle", "source")
    reason = "ineligible" if work.member else "unassigned"
    return Holder(people[duty.primary_id], "dispatch", reason)


def stamp(person):
    return {"id": person.pk, "name": name(person), "role": person.role, "version": person.version}


def configuration(ws, people):
    duty = roster(ws, people)
    return dict(
        version=duty.version,
        primary=duty.primary_id,
        alternate=duty.alternate_id,
        dispatch_minutes=duty.dispatch_minutes,
        follow_minutes=duty.follow_minutes,
        leads=[stamp(p) for p in leads(people)],
        as_of=timezone.now(),
    )
