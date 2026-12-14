# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Ownership is a live projection. Author and decision fields never change owners."""

from collections import Counter, defaultdict
from heapq import nsmallest
from itertools import islice

from django.db.models import Count
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers

from .. import product
from ..access import FINANCE, LEADS
from ..models import Membership
from .access import disqualified
from .duties import order, registers
from .models import DeskSeat

PAGE = 30
GROUPS = ("direct", "queue", "review", "source")


def person(member, ws):
    return dict(
        id=member.pk,
        name=member.user.first_name or member.user.username,
        username=member.user.username,
        role=member.role,
        version=member.version,
        active=bool(member.active and member.user.is_active and member.role in product.roles(ws)),
    )


def visible(ws):
    return Membership.objects.filter(workspace=ws).select_related("user").order_by("pk")


class Office:
    def __init__(self, ws):
        self.ws = ws
        self.today = timezone.localdate()
        self.people = {m.pk: person(m, ws) for m in visible(ws)}
        self.desks = {r.kind: r for r in registers(ws)}
        self.reviewers = {
            roles: {p["id"] for p in self.people.values() if p["active"] and p["role"] in roles}
            for roles in (FINANCE, LEADS)
        }
        self.counts = defaultdict(Counter)
        self.gaps = Counter()
        self.tasks = Counter()
        self.channels = defaultdict(Counter)
        self.away = set(
            DeskSeat.objects.filter(
                workspace=ws,
                active=True,
                team__active=True,
                team__workspace=ws,
                away_until__gte=self.today,
            ).values_list("member_id", flat=True)
        )

    def managed_gaps(self, member=None):
        tasks = self.desks["queue"].query.filter(managed=True, owner__isnull=False)
        if member is not None:
            tasks = tasks.filter(owner_id=member)
        stream = (
            tasks.values_list("pk", "managed", "owner_id", "source", "work_link", named=True)
            .order_by("pk")
            .iterator(chunk_size=500)
        )
        roles = {
            mid: p["role"]
            for mid, p in self.people.items()
            if p["active"] and p["role"] in self.desks["queue"].roles
        }
        while batch := list(islice(stream, 500)):
            yield from disqualified(self.ws, (t for t in batch if t.owner_id in roles), roles)

    def count(self, groups=GROUPS):
        for item in self.desks.values():
            if item.group not in groups:
                continue
            key = item.person + "_id"
            pairs = (
                item.query.exclude(**{key: None})
                .order_by()
                .values_list(key)
                .annotate(n=Count("pk"))
            )
            for owner, n in pairs:
                if owner not in self.people:
                    continue
                self.counts[owner][item.group] += n
                self.channels[owner][item.kind] += n
                if item.group == "review":
                    if not self.reviewers[item.roles] - {owner}:
                        self.gaps[owner] += n
                elif (
                    not self.people[owner]["active"] or self.people[owner]["role"] not in item.roles
                ):
                    self.gaps[owner] += n
                if item.kind in ("task", "queue"):
                    self.tasks[owner] += n

    def card(self, mid):
        member = self.people[mid]
        counts = self.counts[mid]
        return dict(
            **member,
            counts={k: counts[k] for k in GROUPS},
            tasks=self.tasks[mid],
            responsibility=counts["direct"] + counts["queue"] + counts["source"],
            missing=self.gaps[mid],
            away=mid in self.away,
            channels=dict(self.channels[mid]),
        )

    def roster(self):
        self.count()
        self.gaps.update(owner for _, owner in self.managed_gaps())
        people = [self.card(mid) for mid in self.people]
        people.sort(key=lambda p: (-p["missing"], not p["active"], -p["responsibility"], p["id"]))
        return dict(
            people=people,
            day=self.today,
            zone=self.ws.time_zone,
            reviewers=dict(leads=len(self.reviewers[LEADS]), finance=len(self.reviewers[FINANCE])),
        )

    def get(self, member):
        p = self.people.get(member)
        if not p:
            raise Http404
        return p

    def selected(self, member, params):
        p = self.get(member)
        form = Options(data=params)
        form.fields["kind"] = serializers.ChoiceField(choices=("", *self.desks), default="")
        form.is_valid(raise_exception=True)
        data = form.validated_data
        term = data["q"].casefold()
        start = (data["page"] - 1) * PAGE
        total = Counter()
        rows = nsmallest(start + PAGE, self.matches(member, p, data, term, total), key=order)
        return dict(
            member=p,
            counts=total,
            count=total.total(),
            results=rows[start:],
            day=self.today,
        )

    def matches(self, member, p, data, term, total):
        for k, reg in self.desks.items():
            if data["group"] and data["group"] != reg.group or data["kind"] and data["kind"] != k:
                continue
            gaps = dict(self.managed_gaps(member)) if k == "queue" else {}
            for record in reg.values(member).iterator(chunk_size=500):
                entry = reg.entry(record, p, self.reviewers, self.today)
                if entry["id"] in gaps:
                    entry.update(missing=True, requires_change=True)
                if data["missing"] and not entry["missing"]:
                    continue
                if (
                    term
                    and term
                    not in " ".join(
                        [
                            entry["number"],
                            entry["label"],
                            *[str(item) for item in entry["related"].values() if item],
                        ]
                    ).casefold()
                ):
                    continue
                total[k] += 1
                yield entry

    def candidates(self, member, roles, number):
        self.count(groups=("direct", "queue", "source"))
        people = []
        source = self.get(member)
        for key, candidate in self.people.items():
            if key == member or not candidate["active"] or candidate["role"] not in roles:
                continue
            p = self.card(key)
            people.append(
                dict(
                    id=key,
                    name=p["name"],
                    username=p["username"],
                    role=p["role"],
                    version=p["version"],
                    away=p["away"],
                    same_role=p["role"] == source["role"],
                    tasks=p["tasks"],
                    before=p["responsibility"],
                    after=p["responsibility"] + number,
                )
            )
        people.sort(key=lambda p: (p["away"], not p["same_role"], p["before"], p["id"]))
        return people


class Options(serializers.Serializer):
    group = serializers.ChoiceField(choices=("", *GROUPS), default="")
    kind = serializers.CharField(max_length=24, allow_blank=True, default="")
    missing = serializers.BooleanField(default=False)
    q = serializers.CharField(max_length=120, allow_blank=True, default="")
    page = serializers.IntegerField(min_value=1, max_value=1000000, default=1)
