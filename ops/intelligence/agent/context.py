# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A fresh per-turn fact base. No object, view text or previous prompt is serialized to a provider."""

from collections import Counter
from datetime import timedelta
from functools import cached_property
from zoneinfo import ZoneInfo

from django.utils import timezone

from ...access import Conflict
from ...agenda.queue import WorkSignature, worklist
from ...agenda.signals import repeated_offset
from ...foundation.roles import Role
from ...report_read import consistent_read
from ...semantics.catalogue import allowed
from .registry import TOOLS, available, title

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ORDERS = ("priority", "time")
TOPICS = (*TOOLS, "welcome", "explain", "clarify")


def weekday(day, en):
    return WEEKDAYS[day.weekday()] if en else "星期" + "一二三四五六日"[day.weekday()]


def local_clock(req):
    return timezone.localtime(timezone=ZoneInfo(req.workspace.time_zone))


def actor(req):
    return dict(
        name=req.user.get_full_name().strip() or req.user.get_username(),
        role=req.member.role,
        office=req.workspace.name,
    )


class Workload:
    def __init__(self, at):
        self.start = at.date()
        self.end = self.start + timedelta(days=2)
        self.counts = Counter()

    def add(self, row):
        self.counts["open"] += 1
        self.counts[row["window"]] += 1
        if row["priority"] == 0:
            self.counts["urgent"] += 1
        if row["due"] and self.start <= row["due"] <= self.end:
            self.counts["three_days"] += 1

    def summary(self):
        return {
            k: self.counts[k]
            for k in ("open", "late", "today", "future", "none", "urgent", "three_days")
        }


@consistent_read
def workload(req, at):
    totals = Workload(at)
    worklist(req, {"scope": "mine"}, 1, observe=totals.add, at=at)
    return totals.summary()


class Context:
    def __init__(self, req, work, view, thread=None):
        self.req = req
        self.now = local_clock(req)
        self.today = self.now.date()
        self.en = (
            req.data.get("lang") == "en"
            if req.method == "POST"
            else req.query_params.get("lang") == "en"
        )
        self.tools = available(req)
        self.thread = thread
        self.carry = work.get("carry", True)
        self.view = view
        self.prefs = work.get("agent", {})
        self.fallback = work.get("fallback", False)
        self.history = (thread.memory.get("agent") or {}) if thread and self.carry else {}
        self.scope = work.get("scope", thread.scope if thread else "global")
        self.plan = (
            (thread.memory.get("scope") or {}).get("schedule", {}) if thread and self.carry else {}
        )
        self.checks = []
        self.work_snapshot = None
        self.draft = None
        self.intent = None
        self.catalog = None
        self.choices = []
        self.observed_choice = {}
        self.business = None
        self.discover_terms = False
        self.terms = ()

    @property
    def share(self):
        return self.prefs.get("share_counts") is True and "get_my_tasks" in self.tools

    @property
    def order(self):
        return self.prefs.get("order", "priority")

    @cached_property
    def counts(self):
        return workload(self.req, self.now) if "get_my_tasks" in self.tools else {}

    @property
    def clock(self):
        clock = dict(
            now=self.now.isoformat(timespec="seconds"),
            today=self.today.isoformat(),
            weekday=weekday(self.today, self.en),
            zone=self.req.workspace.time_zone,
        )
        if offset := repeated_offset(self.now):
            clock["utc_offset"] = offset
        return clock

    @property
    def screen(self):
        # The caller may supply a view. Project only server-known identifiers and counts.
        kind = self.view.get("kind")
        subjects = allowed(self.req.member.role)
        selected = self.view.get("selected", []) if self.carry else []
        return dict(
            scope=self.scope,
            subject=kind if kind in subjects else "",
            selection=len(selected),
            selected_kinds=sorted({r["kind"] for r in selected if r["kind"] in subjects}),
            filters=len(self.view.get("filters", {})),
            step=self.thread.step if self.thread else 0,
            steps=len(self.thread.steps) if self.thread else 0,
            draft=bool(self.thread and self.thread.draft.get("action")),
        )

    def public(self):
        # Local preflight. Keep private display fields out of projection().
        return dict(
            **self.clock,
            **actor(self.req),
            tools=list(self.tools),
            labels={key: title(key, self.en) for key in self.tools},
            counts=self.counts,
        )

    @property
    def plan_conditions(self):
        if not self.plan:
            return {}
        return {
            k: self.plan[k]
            for k in ("from_on", "through", "away", "nature", "order", "window", "priority", "team")
            if self.plan.get(k)
        }

    def projection(self):
        facts = dict(
            **self.clock,
            language="English" if self.en else "简体中文",
            user="self",
            role=self.req.member.role,
            screen=self.screen,
            order=self.order,
            recent_tools=[name for name in self.history.get("recent", []) if name in TOPICS][-4:],
            tools=self.tools,
        )
        if self.plan_conditions:
            facts["previous_plan"] = self.plan_conditions
        if self.share:
            facts["my_open_work"] = self.counts
        return facts

    def check(self):
        # Called within the same access check as the dispatch or saved reply.
        now = local_clock(self.req)
        if now.date() != self.today:
            raise Conflict()
        if (
            self.thread
            and not type(self.thread)
            .objects.filter(
                pk=self.thread.pk,
                version=self.thread.version,
                owner=self.req.member,
                workspace=self.req.workspace,
                state="active",
            )
            .exists()
        ):
            raise Conflict()
        for check in self.checks:
            check(now)
        self.check_work(now)

    def check_work(self, now):
        # Under the authorization lock, verify the full selected set and
        # any previously shared personal totals in a single pass. Never
        # cache results across model calls or reuse the visible preview.
        shared = self.share and "counts" in self.__dict__
        if not self.work_snapshot:
            if shared and workload(self.req, now) != self.counts:
                raise Conflict()
            return
        params, stamp = self.work_snapshot
        totals = Workload(now) if shared else None
        signature = WorkSignature()
        worklist(
            self.req,
            params,
            1,
            at=now,
            observe=signature.add,
            observe_mine=totals.add if totals else None,
        )
        if signature.stamp(now.date()) != stamp or totals and totals.summary() != self.counts:
            raise Conflict()

    def remember(self, name):
        result = dict(recent=[*self.history.get("recent", []), name][-4:])
        if self.choices:
            result["choices"] = self.choices
            if self.observed_choice:
                result["choice_target"] = self.observed_choice
        if self.terms:
            result["terms"] = list(self.terms)
        elif self.business and not self.business.unclear:
            # Counting a previously explained category does not end the
            # discussion. Preserve its vocabulary only, never rows or totals.
            keys = self.business.breakdown or (self.business.stage,)
            related = [
                "rfq." + key
                for key in keys
                if key and "rfq." + key in self.history.get("terms", ())
            ]
            if related:
                result["terms"] = related
        return result

    def trace(self, name, *, steps=()):
        return dict(
            tool=name,
            steps=list(steps),
            **self.clock,
            screen=self.screen,
            shared_counts=self.share and "counts" in self.__dict__,
            role=self.req.member.role,
        )

    def role_title(self):
        role = Role(self.req.member.role)
        return role.value.capitalize() if self.en else str(role.label)
