# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compute dwell by stage occurrence, never by the number of assigned people."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, time, timedelta
from heapq import nlargest, nsmallest
from itertools import groupby
from operator import attrgetter

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers as s

from ..access import LEADS, require
from ..models import Task
from .actions import panel
from .catalog import catalogue, model, stage_title, title, wait_label
from .models import DutyOffer, DutySpan
from .read import Book, allocation_info, link, offer_info, seconds, visible
from .sources import one

PAGE = 30


class Filters(s.Serializer):
    scope = s.ChoiceField(
        choices=("", "mine", "incoming", "dispatch", "late", "waiting", "review"), default=""
    )
    page = s.IntegerField(min_value=1, max_value=100000, default=1)
    q = s.CharField(max_length=120, allow_blank=True, default="")
    resource = s.CharField(max_length=64, allow_blank=True, default="")
    stage = s.CharField(max_length=120, allow_blank=True, default="")
    shipment = s.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    from_on = s.DateField(required=False)
    through = s.DateField(required=False)
    status = s.ChoiceField(
        choices=("", "open", "ended", "late", "handover_late", "dispatch_late", "complete"),
        default="",
    )

    def validate(self, data):
        if data.get("from_on") and data.get("through") and data["from_on"] > data["through"]:
            raise s.ValidationError("结束日期不得早于起始日期。")
        if any(
            data.get(field) and data[field].year in (1, 9999) for field in ("through", "from_on")
        ):
            raise s.ValidationError("请缩短查询期间。")
        if data["resource"] and data["resource"] not in catalogue():
            raise s.ValidationError("请选择可用业务类型。")
        return data


def filters(req, *, analysis):
    parser = Filters(data=req.query_params)
    parser.is_valid(raise_exception=True)
    allowed = {"q", "resource", "stage", "shipment", "page"}
    allowed.update({"from_on", "through", "status"} if analysis else {"scope"})
    if set(req.query_params) - allowed or any(
        len(req.query_params.getlist(k)) > 1 for k in req.query_params
    ):
        raise s.ValidationError("请核对筛选条件。")
    return parser.validated_data


def names(ws, rows, now):
    """Attach live desk labels only to visible, still open samples on this page."""
    from ..rfq.progress import phase_on, records

    day = timezone.localdate(now)
    enquiries = {
        r["target"]
        for r in rows
        if r["resource"] == "enquiry"
        and not r.get("end")
        and timezone.localdate(r.get("phase_at") or r["start"]) < day
    }
    current = (
        {item.pk: phase_on(item, day) for item in records(ws).filter(pk__in=enquiries)}
        if enquiries
        else {}
    )
    ids = {r["target"] for r in rows if r["resource"] == "task"}
    tasks = (
        dict(Task.objects.filter(workspace=ws, pk__in=ids).values_list("pk", "title"))
        if ids
        else {}
    )
    for r in rows:
        r["subject"] = tasks.get(r["target"], "") if r["resource"] == "task" else ""
        if r["resource"] == "enquiry" and not r.get("end"):
            live = current.get(r["target"])
            if live and live != r["stage"]:
                r.update(current_stage=live, current_stage_label=stage_title("enquiry", live))
    return rows


def base(ws, f):
    rows = DutySpan.objects.filter(workspace=ws)
    for field in ("resource", "stage", "shipment"):
        if f.get(field):
            rows = rows.filter(**{field: f[field]})
    if q := f["q"]:
        found = Task.objects.filter(workspace=ws, title__icontains=q).values("pk")
        rows = rows.filter(
            Q(number__icontains=q)
            | Q(shipment_number__icontains=q)
            | Q(resource="task", target__in=found)
        )
    return rows


def listing(req):
    f = filters(req, analysis=False)
    book = Book(req.workspace, timezone.now())
    q = base(book.ws, f).filter(until=None)
    counts = Counter()
    types = Counter()
    scope = f["scope"]

    def stream():
        for span in q.iterator(chunk_size=400):
            if not book.permitted(req, span):
                continue
            row = book.item(span)
            mine = row["member"] == req.member.pk
            incoming = row["pending"] and row["pending"]["recipient"] == req.member.pk
            kinds = ["all", row["capacity"]]
            if row["late"]:
                kinds.append("late")
            if row["waiting"]:
                kinds.append("waiting")
            if mine:
                kinds.append("mine")
            if incoming:
                kinds.append("incoming")
            counts.update(kinds)
            types[span.resource] += 1
            if not scope or scope in kinds:
                yield row

    end = f["page"] * PAGE
    rows = nsmallest(end, stream(), key=lambda row: (row["due"], row["id"]))[end - PAGE :]
    return dict(
        results=names(book.ws, rows, book.now),
        count=counts[scope or "all"],
        page=f["page"],
        size=PAGE,
        counts=counts,
        as_of=book.now,
        zone=book.ws.time_zone,
        types=[dict(resource=k, label=title(k), count=n) for k, n in types.most_common()],
    )


def describe_interval(obj, stop):
    return dict(
        id=obj.pk,
        owner=obj.owner_id,
        name=obj.owner_name,
        capacity=obj.capacity,
        reason=obj.reason,
        stage=obj.stage,
        stage_label=stage_title(obj.resource, obj.stage),
        phase=str(obj.phase),
        phase_at=obj.phase_at,
        start=obj.since,
        end=obj.until,
        expected=obj.expected,
        due=obj.due,
        dispatch_by=obj.dispatch_by,
        source_due=obj.source_due,
        seconds=seconds(obj.since, stop),
        late_seconds=seconds(max(obj.since, obj.expected), stop),
        partial=obj.partial,
        waiting=obj.waiting,
        waiting_label=wait_label(obj.waiting),
        actor=obj.actor_id,
        actor_name=(obj.actor.user.first_name or obj.actor.user.get_username())
        if obj.actor_id
        else "",
        operation=obj.operation,
        end_operation=obj.end_operation,
        note=obj.note,
        end_reason=obj.end_reason,
    )


def detail(req, key, target):
    book = Book(req.workspace, timezone.now(), resources=[key], targets=[target])
    last = book.get(req, key, target)
    history = (
        DutySpan.objects.filter(workspace=book.ws, resource=key, target=target)
        .select_related("actor__user")
        .order_by("id")
    )
    offers = (
        DutyOffer.objects.filter(workspace=book.ws, span__in=history)
        .select_related("recipient__user", "sender__user")
        .order_by("pk")
    )
    transfers = [offer_info(o, book.people, book.now, history=True) for o in offers]
    if key == "task":
        entries = (
            model("taskallocation")
            .objects.filter(workspace=book.ws, task_id=target)
            .select_related("task", "member__user", "actor__user")
            .defer("basis")
        )
        transfers.extend(allocation_info(a, book.people, book.now, history=True) for a in entries)
    work = one(book.ws, key, target, book.now, book.people, prior=last) if not last.until else None
    item = names(book.ws, [dict(book.item(last), end=last.until)], book.now)[0]
    if last.until:
        item.update(
            seconds=seconds(last.phase_at, last.until),
            responsible_seconds=seconds(last.since, last.until),
            late=last.until > last.expected,
            member=last.owner_id,
            name=last.owner_name,
            capacity=last.capacity,
            reason=last.reason,
            escalation=None,
        )
    return dict(
        item=item,
        ended=last.until,
        **panel(req, book, last, work),
        zone=book.ws.time_zone,
        as_of=book.now,
        history=[describe_interval(span, span.until or book.now) for span in history],
        offers=sorted(transfers, key=lambda o: o["at"]),
    )


def boundary(day):
    return timezone.make_aware(datetime.combine(day, time.min)).astimezone(UTC)


def accepted_baseline(samples):
    # Only completed stages observed from entry can describe end-to-end
    # durations. Nearest-rank P90 retains the actual upper-tail observation.
    n = len(samples)
    return dict(
        measured=n,
        mean_seconds=round(sum(samples) / n) if n else None,
        p90_seconds=sorted(samples)[(n * 9 - 1) // 10] if n else None,
    )


def response_times(spans, transfers, now):
    # Reassignment, withdrawal or a source change can close a request.
    # A team nomination can span several consecutive holding intervals.
    team = [s for s in spans if s.allocation_id]
    response = sum(seconds(s.since, s.until or now) for s in team)
    response += sum(seconds(o.requested_at, o.decision_at or now) for o in transfers)
    late = sum(seconds(max(s.since, s.allocation.target_at), s.until or now) for s in team)
    late += sum(seconds(max(o.requested_at, o.respond_by), o.decision_at or now) for o in transfers)
    overdue = len({s.allocation_id for s in team if (s.until or now) > s.allocation.target_at})
    overdue += sum((o.decision_at or now) > o.respond_by for o in transfers)
    return dict(
        handover_seconds=response,
        handover_late_seconds=late,
        late_requests=overdue,
        requests=len(transfers) + len({s.allocation_id for s in team}),
    )


def bottlenecks(req):
    require(req, LEADS)
    f = filters(req, analysis=True)
    now = timezone.now().astimezone(UTC)
    # Cohorts use the local day the stage started. Durations are not clipped at midnight.
    rows = base(req.workspace, f)
    if f.get("from_on"):
        rows = rows.filter(phase_at__gte=boundary(f["from_on"]))
    if f.get("through"):
        rows = rows.filter(phase_at__lt=boundary(f["through"] + timedelta(days=1)))
    totals = defaultdict(Counter)
    completed = defaultdict(list)
    scope = Counter()

    def stream():
        data = (
            rows.order_by("phase", "id")
            .select_related("allocation")
            .defer("allocation__basis")
            .prefetch_related("offers")
            .iterator(chunk_size=400)
        )
        for phase, group in groupby(data, key=attrgetter("phase")):
            spans = list(group)
            first, last = spans[0], spans[-1]
            if not visible(req.workspace, req.member.role, last):
                continue
            stop = last.until or now
            late = stop > first.expected
            if (
                (f["status"] == "open" and last.until)
                or (f["status"] == "ended" and not last.until)
                or (f["status"] == "late" and not late)
                or (f["status"] == "complete" and (not last.until or first.partial))
            ):
                continue
            elapsed = seconds(first.phase_at, stop)
            extra = seconds(max(first.phase_at, first.expected), stop)
            waits = sum(seconds(s.since, s.until or now) for s in spans if s.waiting)
            dispatch = sum(
                seconds(s.since, s.until or now) for s in spans if s.capacity == "dispatch"
            )
            handovers = sum(
                a.owner_id != b.owner_id for a, b in zip(spans, spans[1:], strict=False)
            )
            transfers = [
                o for s in spans for o in s.offers.all() if o.workspace_id == req.workspace.pk
            ]
            response = response_times(spans, transfers, now)
            if f["status"] == "handover_late" and not response["late_requests"]:
                continue
            if f["status"] == "dispatch_late" and not any(
                s.dispatch_by and (s.until or now) > s.dispatch_by for s in spans
            ):
                continue
            if last.until and not first.partial:
                completed[(last.resource, last.stage)].append(elapsed)
            late_dispatch = sum(
                seconds(max(s.since, s.dispatch_by), s.until or now) for s in spans if s.dispatch_by
            )
            metric = dict(
                count=1,
                open=int(last.until is None),
                ended=int(last.until is not None),
                partial=int(first.partial),
                late=int(late),
                late_seconds=extra,
                seconds=elapsed,
                waiting_seconds=waits,
                dispatch_seconds=dispatch,
                dispatch_late_seconds=late_dispatch,
                **response,
                changes=handovers,
            )
            totals[(last.resource, last.stage)].update(metric)
            scope.update(metric)
            yield dict(
                id=last.pk,
                resource=last.resource,
                target=last.target,
                phase=str(phase),
                stage=last.stage,
                number=last.number,
                shipment_number=last.shipment_number,
                label=title(last.resource),
                stage_label=stage_title(last.resource, last.stage),
                start=first.phase_at,
                end=last.until,
                expected=first.expected,
                seconds=elapsed,
                late_seconds=extra,
                late=late,
                partial=first.partial,
                waiting_seconds=waits,
                dispatch_seconds=dispatch,
                dispatch_late_seconds=late_dispatch,
                **response,
                changes=handovers,
                owner=last.owner_name,
                to=link(last.resource, last.target),
            )

    order = {
        "dispatch_late": "dispatch_late_seconds",
        "handover_late": "handover_late_seconds",
    }.get(f["status"], "late_seconds")
    end = f["page"] * PAGE
    examples = nlargest(end, stream(), key=lambda x: (x[order], x["seconds"], x["id"]))[
        end - PAGE :
    ]
    groups = [
        dict(
            resource=k,
            label=title(k),
            stage=s,
            stage_label=stage_title(k, s),
            **counts,
            **accepted_baseline(completed[(k, s)]),
        )
        for (k, s), counts in totals.items()
    ]
    groups.sort(key=lambda x: (-x[order], -x["late"], -x["seconds"], x["resource"], x["stage"]))
    return dict(
        totals={**scope, **accepted_baseline([n for values in completed.values() for n in values])},
        order=order,
        groups=groups,
        results=names(req.workspace, examples, now),
        page=f["page"],
        size=PAGE,
        count=scope["count"],
        as_of=now,
        zone=req.workspace.time_zone,
    )
