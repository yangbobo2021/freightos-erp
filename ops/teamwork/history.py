# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Actual elapsed times. A replaced owner is not credited with the next owner's work."""

from collections import defaultdict
from datetime import datetime, time, timedelta
from statistics import median

from django.db.models import Exists, OuterRef
from django.utils import timezone
from rest_framework import serializers

from ..models import Audit
from .models import TaskAllocation


def elapsed(start, end):
    if start and end and start <= end:
        return round((end - start).total_seconds() / 60, 1)
    return None


def midpoint(values):
    samples = [v for v in values if v is not None]
    return round(median(samples), 1) if samples else None


def data(ws):
    logs = Audit.objects.filter(workspace=ws, resource="task", target=OuterRef("task_id"))
    return TaskAllocation.objects.filter(workspace=ws).annotate(
        cancelled=Exists(logs.filter(action__in=("supersede", "cancel"))),
        by_owner=Exists(
            logs.filter(
                action__in=("complete", "resolved", "done"), user_id=OuterRef("member__user_id")
            )
        ),
    )


def history(ws, members):
    window = timezone.now() - timedelta(days=180)
    q = data(ws).filter(
        member_id__in=members,
        accepted_at__isnull=False,
        replaced_at=None,
        task__completed_at__gte=window,
        cancelled=False,
        by_owner=True,
    )
    times = defaultdict(list)
    familiarity = defaultdict(int)
    for mid, details, start, end in q.values_list(
        "member_id", "basis__case", "created_at", "task__completed_at"
    ).iterator(chunk_size=500):
        minutes = elapsed(start, end)
        if not details or minutes is None:
            continue
        times[mid, details["type"], details["mode"]].append(minutes)
        if details["customer_id"]:
            familiarity[mid, details["customer_id"]] += 1
    return times, familiarity


def outcome(row, now):
    task = row.task
    done = task.completed_at
    state = (
        "moved"
        if row.replaced_at
        else "cancelled"
        if row.cancelled
        else "done"
        if done
        else "working"
        if row.accepted_at
        else "pending"
    )
    return dict(
        id=row.pk,
        task=task.pk,
        number=task.number,
        title=task.title,
        member=row.member_id,
        name=row.member.user.first_name or row.member.user.username,
        assigned=row.created_at,
        accepted=row.accepted_at,
        replaced=row.replaced_at,
        target=row.target_at,
        completed=done if state == "done" else None,
        state=state,
        by_owner=bool(state == "done" and row.by_owner),
        late=bool(state not in ("moved", "cancelled") and (done or now) > row.target_at),
        response=elapsed(row.created_at, row.accepted_at),
        total=elapsed(task.created_at, done) if state == "done" else None,
        handling=elapsed(row.accepted_at, done) if state == "done" and row.by_owner else None,
        method=row.method,
        reason=row.reason,
        previous=row.previous_id,
    )


def totals(rows):
    done = [r for r in rows if r["state"] == "done"]
    open_rows = [r for r in rows if r["state"] in ("working", "pending")]
    return dict(
        assigned=len(rows),
        accepted=sum(bool(r["accepted"]) for r in rows),
        open=len(open_rows),
        pending=sum(r["state"] == "pending" for r in rows),
        moved=sum(r["state"] == "moved" for r in rows),
        cancelled=sum(r["state"] == "cancelled" for r in rows),
        overdue=sum(r["late"] for r in open_rows),
        done=len(done),
        within=sum(not r["late"] for r in done),
        response=midpoint(r["response"] for r in rows),
        responding=sum(r["response"] is not None for r in rows),
        total=midpoint(r["total"] for r in done),
        handling=midpoint(r["handling"] for r in done),
        handled=sum(r["handling"] is not None for r in done),
    )


class Window(serializers.Serializer):
    days = serializers.IntegerField(min_value=1, max_value=366, default=30)
    member = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    page = serializers.IntegerField(min_value=1, max_value=1000000, default=1)
    filter = serializers.ChoiceField(
        choices=["", "late", "open", "moved", "cancelled", "done", "pending"], default=""
    )


def report(req, team):
    form = Window(data=req.query_params)
    form.is_valid(raise_exception=True)
    opts = form.validated_data
    now = timezone.now()
    start = timezone.localdate() - timedelta(days=opts["days"] - 1)
    q = data(req.workspace).filter(
        team=team, created_at__gte=timezone.make_aware(datetime.combine(start, time.min))
    )
    q = (
        q.select_related("task", "member__user")
        .defer("basis", "task__notes", "task__customer_draft")
        .order_by("-created_at", "-pk")
    )
    all_rows = []
    showing = []
    by_member = defaultdict(list)
    key = opts["filter"]
    for a in q.iterator(chunk_size=500):
        r = outcome(a, now)
        by_member[r["member"]].append(r)
        if opts.get("member") and opts["member"] != r["member"]:
            continue
        all_rows.append(r)
        if (
            not key
            or key == r["state"]
            or key == "late"
            and r["late"]
            or key == "open"
            and r["state"] in ("working", "pending")
        ):
            showing.append(r)
    offset = 30 * (opts["page"] - 1)
    return dict(
        start=start,
        now=now,
        days=opts["days"],
        results=showing[offset : offset + 30],
        count=len(showing),
        totals=totals(all_rows),
        members=[dict(member=k, name=v[0]["name"], **totals(v)) for k, v in by_member.items()],
    )
