# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare business sources, open spans and handover history without repairing on read."""

from collections import Counter
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..foundation.roles import LEADS
from ..report_read import consistent_read
from .catalog import catalogue
from .ledger import invalid_offer
from .models import DutyOffer, DutyRoster, DutySpan
from .roster import resolve, serving
from .sources import fetch, one


@consistent_read
def inspect_office(ws):
    now = timezone.now()
    people = serving(ws)
    roster = DutyRoster.objects.filter(workspace=ws).first()
    counts = Counter()
    failures = Counter()
    examples = []

    def fail(code, key="", pk=None):
        failures[code] += 1
        if len(examples) < 30:
            examples.append(dict(code=code, resource=key, target=pk))

    if not roster or any(
        not people.get(i) or people[i].role not in LEADS
        for i in (roster.primary_id, roster.alternate_id)
        if i
    ):
        fail("invalid_dispatcher")
        roster = None

    opened = {}
    last = None
    data = DutySpan.objects.filter(workspace=ws).order_by("resource", "target", "id")
    for span in data.iterator(chunk_size=500):
        key = span.resource, span.target
        counts["intervals"] += 1
        prior = last if last and (last.resource, last.target) == key else None
        if prior:
            if not prior.until or prior.until > span.since:
                fail("overlap", *key)
            if prior.end_reason != "completed" and prior.until != span.since:
                fail("gap", *key)
            if prior.phase == span.phase and (
                prior.phase_at,
                prior.stage,
                prior.expected,
                prior.partial,
            ) != (span.phase_at, span.stage, span.expected, span.partial):
                fail("stage_baseline_changed", *key)
        if not prior or prior.phase != span.phase:
            counts["stages"] += 1
            if span.phase_at != span.since:
                fail("missing_stage_start", *key)
        if not span.owner_name.strip():
            fail("unnamed_holder", *key)
        if span.until is None:
            if key in opened:
                fail("multiple_holders", *key)
            opened[key] = span
            counts[span.capacity] += 1
            if span.owner_id not in people:
                fail("inactive_holder", *key)
            if (span.capacity == "dispatch") != (span.dispatch_by is not None):
                fail("invalid_dispatch_target", *key)
        last = span
    counts["open"] = len(opened)
    offers = {}
    for offer in (
        DutyOffer.objects.filter(workspace=ws, state="pending").select_related("span").iterator()
    ):
        key = offer.span.resource, offer.span.target
        counts["pending"] += 1
        offers[key] = offer
        if opened.get(key) != offer.span:
            fail("detached_offer", *key)
        if offer.recipient_id not in people or offer.sender_id not in people:
            fail("inactive_participant", *key)
    with timezone.override(ZoneInfo(ws.time_zone)):
        for key, spec in catalogue().items():
            if not spec.tracked(ws):
                continue
            counts["sources"] += 1
            for work in fetch(ws, key, None, now, people, existing=opened):
                counts["active"] += 1
                ref = key, work.target
                span = opened.pop(ref, None)
                if not span:
                    fail("missing_holder", *ref)
                    continue
                if (offer := offers.get(ref)) and invalid_offer(offer, span, work, people):
                    # Expiry blocks acceptance. Only classify it as a calendar
                    # change if the recorded offer still verifies on its issue day.
                    original = None
                    if key == "enquiry" and timezone.localdate(
                        offer.requested_at
                    ) < timezone.localdate(now):
                        original = one(ws, key, work.target, offer.requested_at, people, prior=span)
                    if original and not invalid_offer(offer, span, original, people):
                        counts["offers_to_recheck"] += 1
                    else:
                        fail("outdated_offer", *ref)
                if work.stage != span.stage:
                    fail("stage_changed", *ref)
                if roster:
                    expected = resolve(
                        work, people, roster, span if work.stage == span.stage else None
                    )
                    if (expected.person.pk, expected.capacity) != (span.owner_id, span.capacity):
                        fail("holder_mismatch", *ref)
    for key, pk in opened:
        fail("inactive_source", key, pk)
    return dict(
        workspace=ws.pk,
        as_of=now.isoformat(),
        counts=counts,
        failures=failures,
        examples=examples,
        ok=not failures,
    )
