# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One current obligation per request, including files received without a service case."""

from dataclasses import dataclass
from datetime import date, datetime

from django.db.models import F
from django.utils import timezone

from ..boards.base import route
from ..metrics.query import chunks
from ..models import Document, Task
from ..portal.models import PaperIssue, PaperRequest
from ..portal.submissions import DUTY, PENDING, SLUG
from . import flow
from .models import ENDED, ServiceCase

WAITING = frozenset(("file", "waiting", "sent", "delivered"))


def clock(due, task, today, now):
    if task:
        due = min(due, task.due_on)
    target = task.target_at if task else None
    return due, target, due < today or bool(target and target < now)


@dataclass
class Obligation:
    case: ServiceCase | None
    paper: PaperRequest | None
    task: Task | None
    document: Document | None
    active: bool
    customer: bool
    due: date
    target: datetime | None
    late: bool

    @property
    def record(self):
        return self.case or self.paper

    def priority(self):
        # A date-only deadline covers the local day. A team target can shorten it.
        day = self.due
        at = 24 * 3600
        if self.target:
            local = timezone.localtime(self.target)
            if local.date() <= day:
                day = local.date()
                at = local.hour * 3600 + local.minute * 60 + local.second
        return not self.late, day, at, self.customer, self.record.number

    def basis(self):
        def version(o):
            return (o.pk, o.version) if o else None

        t = self.task
        return (
            version(self.case),
            version(self.paper),
            version(self.document),
            version(t),
            (t.owner_id, t.owner.active, t.owner.user.is_active, t.owner.role)
            if t and t.owner_id
            else None,
            t.team_id if t else None,
            self.active,
            self.customer,
            self.late,
            self.due,
            self.target,
        )


def reviewed(ws, papers):
    """Only the current, accepted version of the requested original may identify a document."""
    result = {}
    accepted = [r.pk for r in papers if r.state == "accepted"]
    for batch in chunks(accepted):
        issues = (
            PaperIssue.objects.filter(
                workspace=ws,
                request_id__in=batch,
                revision=F("request__revision"),
                decision="accept",
                document__workspace=ws,
                document__shipment_id=F("request__shipment_id"),
                document__kind=F("request__kind"),
                document__checksum=F("checksum"),
            )
            .select_related("document")
            .only(
                "request_id",
                "document__number",
                "document__version",
                "document__reviewed_by_id",
                "document__archived_reason",
            )
        )
        for i in issues:
            result[i.request_id] = i.document
    return result


def customer_work(ws, *, job, case=None, selected=None, files, now):
    """Callers supply a scoped job, case or original. Never read private text, file bytes or prices."""
    today = timezone.localdate(now)
    if selected:
        case = selected.case
    if case:
        cases = [case]
    elif job and not selected:
        cases = list(
            ServiceCase.objects.filter(workspace=ws, shipment=job)
            .exclude(state__in=ENDED)
            .only(
                "number",
                "state",
                "version",
                "due_on",
                "kind",
                "portal_id",
                "shipment_id",
                "customer_id",
            )
        )
    else:
        cases = []
    papers = {}
    standalone = []
    if files:
        if selected and not case:
            standalone = [selected]
        if job and not (selected or case):
            standalone = list(
                PaperRequest.objects.filter(
                    workspace=ws,
                    shipment=job,
                    case=None,
                    state__in=PENDING,
                    access__workspace=ws,
                    access__customer_id=job.customer_id,
                ).defer("message", "closure")
            )
        # A case can have older completed or discontinued requests. All active work belongs to the latest one.
        for ids in chunks([c.pk for c in cases if c.portal_id]):
            for r in (
                PaperRequest.objects.filter(
                    workspace=ws,
                    case_id__in=ids,
                    access_id=F("case__portal_id"),
                    shipment_id=F("case__shipment_id"),
                    access__workspace=ws,
                    access__customer_id=F("case__customer_id"),
                    shipment__workspace=ws,
                    shipment__customer_id=F("case__customer_id"),
                )
                .defer("message", "closure")
                .order_by("-pk")
            ):
                papers.setdefault(r.case_id, r)
    pairs = [(c, papers.get(c.pk)) for c in cases] + [(None, r) for r in standalone]
    # Bind the actual task even when the caller lacks document rights. A restricted answer
    # exposes case status, owner and deadline only, without the original or its work link.
    links = {flow.path(c): ("case", c.pk) for c in cases}
    for ids in chunks([c.pk for c in cases if c.state in ("file", "receipt")]):
        live = PaperRequest.objects.filter(
            workspace=ws,
            case_id__in=ids,
            state__in=PENDING,
            shipment_id=F("case__shipment_id"),
            access_id=F("case__portal_id"),
        ).values_list("pk", "case_id")
        links.update({route(SLUG, pk): ("case", cid) for pk, cid in live})
    links.update({route(SLUG, r.pk): ("paper", r.pk) for r in standalone})
    tasks = {}
    for paths in chunks(links):
        for t in (
            Task.objects.filter(
                workspace=ws,
                managed=True,
                completed_at=None,
                work_link__in=paths,
                source__in=(DUTY, flow.SOURCE),
            )
            .select_related("owner__user", "team")
            .defer("notes", "customer_draft", "resolution", "title")
            .order_by("pk")
        ):
            tasks[links[t.work_link]] = t
    docs = reviewed(ws, [*papers.values(), *standalone])
    rows = []
    for c, r in pairs:
        active = c.state not in ENDED if c else r.state in PENDING
        customer = c.state in WAITING if c else r.state in ("change", "requested")
        task = tasks.get(("case", c.pk) if c else ("paper", r.pk)) if active else None
        due, target, late = clock(c.due_on if c else r.due, task, today, now)
        rows.append(
            Obligation(
                c,
                r,
                task,
                docs.get(r.pk) if r else None,
                active,
                customer,
                due,
                target,
                active and late,
            )
        )
    return sorted(rows, key=Obligation.priority)


def covered_documents(job):
    """The live file-check duty includes reviewing its own accepted original only."""
    prefix = f"/work/{flow.SLUG}/"
    ids = []
    for t in job.tasks.all():
        if (
            not t.completed_at
            and t.source == flow.SOURCE
            and t.managed
            and t.work_link.startswith(prefix)
        ):
            key = t.work_link.removeprefix(prefix)
            if key.isdecimal():
                ids.append(int(key))
    covered = set()
    for batch in chunks(ids):
        active = PaperIssue.objects.filter(
            workspace_id=job.workspace_id,
            request__workspace_id=job.workspace_id,
            request__shipment=job,
            request__case_id__in=batch,
            request__case__workspace_id=job.workspace_id,
            request__case__shipment=job,
            request__case__state="filing",
            request__state="accepted",
            revision=F("request__revision"),
            decision="accept",
            document__shipment=job,
            document__checksum=F("checksum"),
        )
        covered.update(active.values_list("document_id", flat=True))
    return covered
