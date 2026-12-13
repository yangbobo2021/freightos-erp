# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Capacity-constrained assignment with auditable, workspace-local observations."""

import hashlib
import json
from collections import Counter
from datetime import datetime, time, timedelta

from django.db.models import Count
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer

from .. import product
from ..access import Conflict, record_event, revise
from ..localization import message as localized
from ..models import Task
from .access import group, in_scope, requirements
from .config import describe, status
from .history import history, midpoint
from .models import TaskAllocation


def target(t, team):
    limit = team.urgent if t.priority == "high" else team.minutes
    planned = t.created_at + timedelta(minutes=limit)
    if t.due_on <= timezone.localdate(planned):
        planned = min(planned, timezone.make_aware(datetime.combine(t.due_on, time.max)))
    return min(planned, t.target_at) if t.target_at else planned


def queue(ws):
    return product.tasks(ws, Task.objects.filter(workspace=ws, completed_at=None))


def loads(ws):
    return Counter(
        dict(
            queue(ws).exclude(owner=None).order_by().values_list("owner_id").annotate(n=Count("*"))
        )
    )


def case(t, team):
    job = t.shipment
    kind = group(t)
    return dict(
        id=t.pk,
        version=t.version,
        number=t.number,
        title=t.title,
        type=kind,
        link=t.work_link,
        shipment=t.shipment_id,
        job=job.number if job else "",
        revision=job.version if job else None,
        customer=job.customer_name if job else "",
        customer_id=job.customer_id if job else None,
        mode=job.mode if job else {"sea": "ocean", "air": "air"}.get(kind, ""),
        category=job.category if job else "",
        direction=job.direction if job else "",
        owner=t.owner_id,
        team=t.team_id,
        created=t.created_at,
        due=t.due_on,
        priority=t.priority,
        target=target(t, team),
        applicable=in_scope(team, t),
    )


class Selection(serializers.Serializer):
    task = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    version = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    member = serializers.IntegerField(
        min_value=1, max_value=2**63 - 1, required=False, allow_null=True
    )


class Plan(serializers.Serializer):
    items = Selection(many=True, allow_empty=False, max_length=50)
    digest = serializers.RegexField("^[a-f0-9]{64}$", required=False)
    reason = serializers.CharField(max_length=300, allow_blank=True, default="")


def rank(candidate):
    # Prefer comparable evidence over previous misses, then balance open work.
    c = candidate
    return (
        bool(c["reason"]),
        c["at_risk"] is True,
        (c["open"] + 1) / c["capacity"]
        - 0.15 * c["job_owner"]
        - 0.025 * min(c["customer_cases"], 4),
        c["at_risk"] is None,
        c["minutes"] or 0,
        c["member"],
    )


def suggestions(ws, team, items, tasks):
    now = timezone.now()
    seats = list(team.seats.all())
    times, customers = history(ws, [s.member_id for s in seats])
    occupancy = loads(ws)
    result = []
    rows = [(case(t, team), t) for t in tasks.values()]
    for info, t in sorted(rows, key=lambda x: (x[0]["target"], x[1].priority, x[1].pk)):
        item = items[t.pk]
        if t.version != item["version"]:
            raise Conflict("任务已更新，请重新选择。")
        if not info["applicable"]:
            raise ValidationError(localized("{0} 与团队承接范围不符。", t.number))
        need = requirements(t)
        candidates = []
        for seat in seats:
            member = seat.member
            mid = member.pk
            opened = occupancy[mid] - int(mid == t.owner_id)
            reason = (
                status(seat)
                or need.exclusion(member)
                or ("full" if opened >= seat.capacity else "")
            )
            sample = times[mid, info["type"], info["mode"]]
            estimate = midpoint(sample) if len(sample) >= 3 else None
            candidates.append(
                dict(
                    member=mid,
                    name=member.user.first_name or member.user.username,
                    role=member.role,
                    reason=reason,
                    open=opened,
                    capacity=seat.capacity,
                    job_owner=bool(t.shipment_id and t.shipment.owner_id == mid),
                    customer_cases=customers[mid, info["customer_id"]],
                    samples=len(sample),
                    minutes=estimate,
                    at_risk=estimate > (info["target"] - now).total_seconds() / 60
                    if estimate is not None
                    else None,
                )
            )
        candidates.sort(key=rank)
        valid = [c["member"] for c in candidates if not c["reason"]]
        preferred = valid[0] if valid else None
        selected = item.get("member") or preferred
        if selected and selected not in valid:
            raise Conflict("所选成员当前不能处理该任务，请重算分派。")
        same = bool(selected and selected == t.owner_id and t.team_id == team.pk)
        changed = bool(selected and not same)
        manual = bool(changed and (preferred != selected or t.owner_id and t.owner_id != selected))
        if changed:
            occupancy[selected] += 1
            if t.owner_id:
                occupancy[t.owner_id] -= 1
        result.append(
            dict(
                case=info,
                operation=need.operation,
                source_version=need.version,
                candidates=candidates,
                preferred=preferred,
                member=selected,
                changed=changed,
                manual=manual,
            )
        )
    return result


def allocate(req, t, team, row, method, reason):
    previous = t.owner_id
    live = TaskAllocation.objects.filter(task=t, workspace=req.workspace, replaced_at=None).first()
    if live:
        revise(live, replaced_at=timezone.now())
    deadline = row["case"]["target"]
    revise(t, owner_id=row["member"], team=team, target_at=deadline)
    entry = TaskAllocation.objects.create(
        workspace=req.workspace,
        task=t,
        team=team,
        member_id=t.owner_id,
        actor=req.member,
        previous_id=previous,
        method=method,
        reason=reason,
        target_at=deadline,
        basis=json.loads(JSONRenderer().render(dict(row, team_version=team.version))),
    )
    record_event(
        req,
        t,
        "route_task",
        team=team.number,
        member=t.owner_id,
        previous=previous,
        method=method,
        allocation=entry.pk,
        reason=reason,
        target_at=deadline,
    )
    return entry.pk


def route_rule(req, t, rule):
    team = rule.team
    t.target_at = target(t, team)
    t.save(update_fields=["target_at"])
    if rule.auto_assign and team.active:
        row = suggestions(req.workspace, team, {t.pk: dict(version=t.version)}, {t.pk: t})[0]
        if row["member"]:
            allocate(req, t, team, row, "rule", f"{rule.pk} · v{rule.version}")
            return
    record_event(
        req,
        t,
        "queue_task",
        team=team.number,
        rule=rule.pk,
        requested=rule.auto_assign,
        target_at=t.target_at,
    )


def build(req, team, commit):
    if not team.active:
        raise ValidationError("该团队已暂停，请改选可接单团队。")
    form = Plan(data=req.data)
    form.is_valid(raise_exception=True)
    payload = form.validated_data
    items = {m["task"]: m for m in payload["items"]}
    if len(items) != len(payload["items"]):
        raise ValidationError("同一任务只能选择一次。")
    tasks = queue(req.workspace).select_related("shipment").in_bulk(list(items))
    if set(tasks) != set(items):
        raise Conflict("存在已完结或不可用的任务，请刷新列表。")
    results = suggestions(req.workspace, team, items, tasks)
    basis = dict(
        actor=req.member.pk,
        role=req.member.role,
        day=timezone.localdate(),
        team=describe(team),
        results=results,
    )
    digest = hashlib.sha256(JSONRenderer().render(basis)).hexdigest()
    changes = [r for r in results if r["changed"]]
    response = dict(
        results=results, count=len(changes), manual=any(r["manual"] for r in changes), digest=digest
    )
    if not commit:
        return response
    if digest != payload.get("digest"):
        raise Conflict("方案依据发生变化，请重新核算。")
    if not changes:
        raise ValidationError("没有可执行的分派。")
    if response["manual"] and not payload["reason"]:
        raise ValidationError("改派或调整推荐人选，请记录依据。")
    response["assigned"] = [
        allocate(
            req,
            tasks[r["case"]["id"]],
            team,
            r,
            "override" if r["manual"] else "suggested",
            payload["reason"],
        )
        for r in changes
    ]
    return response
