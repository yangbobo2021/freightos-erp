# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Materialize the actionable state of a source. Never assign from a page read."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from django.db.models import Exists, OuterRef, Prefetch
from django.utils import timezone

from ..air.common import PLANNING
from ..foundation.roles import DESK, FINANCE, LEADS, OPERATIONS
from ..models import Role, Stage
from .catalog import EXCHANGE, WAIT, catalogue, model


@dataclass(frozen=True)
class Work:
    resource: str
    target: int
    number: str
    stage: str
    path: str
    version: int
    roles: tuple
    member: int | None
    deadline: datetime | None
    shipment: int | None = None
    shipment_number: str = ""
    review: bool = False
    excludes: tuple = ()
    waiting: str = ""
    source_bound: bool = False
    allocation: int | None = None
    revisions: tuple = ()

    def permits(self, person):
        return bool(person and person.role in self.roles and person.pk not in self.excludes)


def moment(value):
    if isinstance(value, datetime):
        return value.astimezone(UTC)
    if isinstance(value, date):
        return timezone.make_aware(datetime.combine(value, time.max)).astimezone(UTC)
    return None


def query(ws, key):
    if key == "enquiry":
        from ..rfq.progress import records

        return records(ws)
    if key == "supplierpacket":
        from ..payables.views import packets

        return packets().filter(workspace=ws)
    cls = model(key)
    rows = cls.objects.filter(workspace=ws)
    large = [
        f.name
        for f in cls._meta.fields
        if f.get_internal_type() in ("BinaryField", "TextField", "JSONField")
    ]
    if large:
        rows = rows.defer(*large)
    if key == "quote":
        return rows.select_related(
            "publication", "successor", "enquiry__rfq", "enquiry__opportunity"
        ).defer("publication__presentation", "enquiry__original", "enquiry__body")
    if key == "openingreturn":
        return rows.select_related("line")
    if key == "brief":
        return rows.prefetch_related(
            Prefetch(
                "assignments",
                queryset=model("planassignment").objects.filter(state="open"),
                to_attr="active_assignments",
            )
        )
    if key == "consol":
        linked = model("shipment").objects.filter(workspace=ws, consol=OuterRef("pk"))
        return rows.annotate(
            has_jobs=Exists(linked), working=Exists(linked.exclude(stage__in=Stage.terminal()))
        )
    if key == "freightbill":
        lines = (
            model("billline")
            .objects.filter(workspace=ws, reserved=True)
            .select_related("charge__shipment")
            .defer("shipment")
            .prefetch_related("charge__payments")
        )
        return rows.prefetch_related(
            Prefetch("lines", queryset=lines, to_attr="current_lines"),
            Prefetch(
                "contacts",
                queryset=model("billcontact")
                .objects.filter(workspace=ws, event="disputed")
                .order_by("-pk"),
                to_attr="disputes",
            ),
        )
    if key == "collectionaction":
        newer = cls.objects.filter(
            workspace=ws,
            party=OuterRef("party"),
            currency=OuterRef("currency"),
            pk__gt=OuterRef("pk"),
        )
        return rows.exclude(kind="close").filter(~Exists(newer))
    if key == "task":
        rows = rows.prefetch_related(
            Prefetch(
                "allocations",
                queryset=model("taskallocation")
                .objects.filter(workspace=ws)
                .only("task_id", "member_id", "previous_id", "accepted_at", "replaced_at")
                .order_by("pk"),
                to_attr="routing_history",
            )
        )
    if key == "charge":
        rows = rows.prefetch_related("payments")
    if key == "oceanbill":
        rows = rows.select_related("booking")
    if key == "supplierbid":
        rows = rows.select_related("enquiry__rfq", "enquiry__opportunity").defer(
            "enquiry__original", "enquiry__body"
        )
    if hasattr(cls, "shipment_id"):
        rows = rows.select_related("shipment")
    return rows


def first(obj, *names):
    return next((value for k in names if (value := getattr(obj, k, None)) is not None), None)


def review_rights(spec, obj):
    """Use the command's review roles. A draft awaiting approval is not an author task."""
    from ..boards.base import BOARDS
    from ..controls.models import Reviewed
    from ..teamwork.access import next_step

    board = BOARDS[spec.board]
    key, state = obj._meta.model_name, obj.state
    if (
        state == "review"
        and spec.board
        in {
            "broker-cases",
            "dispatch-notices",
            "service-cases",
            "air-declarations",
            "certificates",
            "dossiers",
            "advance-reports",
        }
        or key == "oceanbill"
        and state == "sent"
        or key == "screening"
        and state == "submitted"
        or key == "certificate"
        and state == "received"
    ):
        # These phases use the current revision/plan or match authors. The
        # same resolver is used by controlled tasks before a team nomination.
        eligibility = next_step(None, board, obj)
        return eligibility.roles, eligibility.blocked

    if (
        state == "review"
        or state == "draft"
        and (isinstance(obj, Reviewed) and key != "screening" or key == "portmanifest")
        or key == "agencyaccount"
        and state == "checking"
        or key == "aircredential"
        and state == "pending"
    ):
        command = board.commands.get("verify" if key == "aircredential" else "review")
        if command is None:
            command = board.commands.get("approve")
        if command is None or command.when and not command.when(obj):
            return None
        roles = tuple(role for role in (command.roles or board.write) if role in board.read)
        prior = {
            actor
            for field in (
                "author",
                "editor",
                "prepared",
                "applicant",
                "actor",
                "by",
                "submitted_by",
                "prepared_by",
                "worker",
            )
            if (actor := getattr(obj, field + "_id", None))
        }
        if key == "entry":
            prior.update(obj.invoices.filter(void_reason="").values_list("author_id", flat=True))
            if version := obj.versions.first():
                prior.add(version.author_id)
        return roles, tuple(sorted(prior))
    return None


def source(ws, key, obj, now, people, *, gaps=(), prior=None):
    spec = catalogue()[key]
    if not spec.tracked(ws) or obj.workspace_id != ws.pk:
        return None
    state = first(obj, "stage", "state", "phase", "status") or "open"
    if spec.board:
        state = obj.state
    if spec.states and state not in spec.states.split():
        if key != "quote" or not (
            state == "void"
            and getattr(obj, "publication", None)
            and obj.publication.status == "change"
            and not obj.publication.abandoned_at
            and not hasattr(obj, "successor")
        ):
            return None
    roles = spec.roles
    review = state in spec.review.split()
    excluded = (getattr(obj, spec.excludes + "_id"),) if spec.excludes and review else ()
    who = getattr(obj, "owner_id", None)
    bound = hasattr(obj, "owner_id")
    number = getattr(obj, "number", None) or "#" + str(obj.pk)
    job = (
        obj
        if key == "shipment"
        else getattr(obj, "shipment", None)
        if hasattr(type(obj), "shipment_id")
        else None
    )
    deadline = first(obj, "target_at", "due_at", "due_on", "next_on", "deadline", "cutoff")
    label = ""
    v = obj.version
    revisions = ()
    allocation = None
    params = dict(obj.__dict__, pk=obj.pk)
    if key == "openingreturn":
        params["batch"] = obj.line.batch_id
    path = spec.path.format(**params)
    if key == "enquiry":
        from ..rfq.progress import manager, phase_on, project

        row = project(obj, now, role=Role.ADMIN)
        if not row["active"]:
            return None
        state = row["stage"]
        who = row["owner"]
        bound = True
        deadline = row["due"]
        # Independent version sequences can change without changing their maximum.
        revisions = (
            obj.version,
            getattr(getattr(obj, "rfq", None), "version", 0),
            getattr(getattr(obj, "opportunity", None), "version", 0),
        )
        v = max(revisions)
        # A validity date can pass with no business write. Re-evaluate today's
        # facts on the original entry day before attributing a change to time.
        # Keep the observed clock, but bind any new offer to today's actual stage.
        if prior and state != prior.stage:
            entry = timezone.localdate(prior.phase_at)
            if entry < timezone.localdate(now) and phase_on(obj, entry) == prior.stage:
                revisions += (("calendar_stage", state),)
                state = prior.stage
        if state in ("waiting", "buying", "feedback"):
            label = WAIT[state]
    elif key == "supplierbid":
        from ..rfq.progress import manager

        if (
            obj.enquiry.state in ("archived", "won")
            or obj.edition != obj.enquiry.edition
            or getattr(getattr(obj.enquiry, "rfq", None), "loss", "")
            or getattr(getattr(obj.enquiry, "opportunity", None), "phase", "") in ("lost", "won")
        ):
            return None
        who = getattr(manager(obj.enquiry), "owner_id", None) or obj.requester_id
        label = WAIT["supplierbid"]
    elif key == "quote":
        from ..rfq.progress import manager

        release = getattr(obj, "publication", None)
        deadline = obj.valid_until
        if obj.source_changed:
            state = "change"
            review = False
        elif release:
            if release.status == "declined" or release.abandoned_at:
                return None
            state = release.status
            who = release.owner_id
            deadline = release.follow_on or release.replied_on or deadline
            if state in ("issued", "received"):
                label = WAIT["quote"]
        elif review:
            roles = LEADS
        if not review and not who and obj.enquiry_id:
            who = getattr(manager(obj.enquiry), "owner_id", None)
    elif key == "task":
        if obj.completed_at:
            return None
        if obj.managed and obj.work_link.startswith("/work/"):
            path = obj.work_link
            if obj.pk in gaps:
                who = None
            bound = True
        if obj.team_id and obj.routing_history:
            last = obj.routing_history[-1]
            if last.member_id == obj.owner_id and not last.replaced_at and not last.accepted_at:
                # Repeated nominations never make an unconfirmed candidate the holder.
                who = next(
                    (a.member_id for a in reversed(obj.routing_history) if a.accepted_at),
                    obj.routing_history[0].previous_id,
                )
                if obj.managed and who in people:
                    from ..teamwork.access import requirements

                    if requirements(obj).exclusion(people[who]):
                        who = None
                if last.member_id in people and obj.pk not in gaps:
                    allocation = last.pk
                    path = f"/tasks/{obj.pk}"
                else:
                    # An invalid nomination must come back to an authorized dispatcher.
                    who = None
        if obj.target_at:
            deadline = obj.target_at
        # Reuse the routing vocabulary to keep distinct work queues visible
        # in dwell analysis. A nomination or title edit is not a new stage.
        from ..teamwork.access import group

        domain = group(obj)
        state = "follow" if domain == "manual" else "follow_" + domain
    elif key == "shipment":
        if obj.stage in Stage.terminal():
            return None
        deadline = first(obj, "eta", "delivery_on")
    elif key == "leg":
        if obj.void_reason or obj.arrived_at or not job or job.stage in Stage.terminal():
            return None
        state = "arrival" if obj.departed_at else "planned_departure"
        deadline = obj.arrive_at if obj.departed_at else obj.depart_at
        who = job.owner_id
        roles = DESK
        number = f"{job.number} / {obj.sequence}"
    elif key == "consol":
        if obj.has_jobs and not obj.working:
            return None
        deadline = obj.cutoff or obj.etd
    elif key == "document":
        if obj.archived_reason or obj.reviewed_by_id:
            return None
        state = "verify"
        who = job.owner_id if job else None
    elif key == "brief":
        who = obj.actor_id
        if obj.active_assignments:
            a = obj.active_assignments[0]
            deadline = a.due_on
            if a.recipient_id in people and people[a.recipient_id].role == a.role:
                who = a.recipient_id
                roles = (a.role,)
            else:
                # The author must recall an invalid referral in the original plan.
                state = "recall"
        bound = True
    elif key == "carriernotice":
        roles = OPERATIONS if obj.mode == "ocean" else PLANNING
    elif key == "openingbatch" and obj.kind == "balances":
        roles = FINANCE
        path = f"/opening-balances/{obj.pk}"
    elif key == "collectionaction":
        from urllib.parse import urlencode

        path = "/collections?" + urlencode(dict(party=obj.party, code=obj.currency))
        state = "promise" if obj.kind == "promise" and not obj.stop_at else "collect"
        if state == "promise":
            deadline = min(v for v in (deadline, obj.pay_by) if v is not None)
            label = WAIT["payment"]
    elif key == "charge":
        from ..ledger import received

        if obj.state == "invoiced" and received(obj) >= obj.amount:
            return None
    elif key == "freightbill":
        from ..ledger import received

        if (
            state in ("issued", "held", "adjusting")
            and obj.current_lines
            and all(
                line.charge.state == "void" or received(line.charge) >= line.charge.amount
                for line in obj.current_lines
            )
        ):
            return None
        jobs = {
            line.charge.shipment_id: line.charge.shipment
            for line in obj.current_lines
            if line.charge.shipment_id
        }
        if len(jobs) == 1:
            job = next(iter(jobs.values()))
        if not review:
            who = obj.disputes[0].owner_id if state == "held" and obj.disputes else obj.preparer_id
    elif key == "billcredit" and getattr(obj, "supplier_note_id", None):
        return None
    elif key == "supplierpacket":
        if obj.archived_reason or obj.linked:
            return None
        who = obj.actor_id
    elif key == "fundsorder" and not review:
        who = obj.applicant_id
    elif key in ("costaccrual", "statementdelivery"):
        who = obj.actor_id
    elif spec.board:
        if key == "oceanbill":
            if obj.booking.state in ("closed", "cancelled", "rejected"):
                return None
            deadline = obj.valid_until
        if key == "airbooking":
            roles = PLANNING
        if key == "seaclaim" and obj.closed_at:
            return None
        if rights := review_rights(spec, obj):
            roles, excluded = rights
            review = True
        if not bound and not review:
            who = first(obj, "operator_id", "worker_id", "author_id", "actor_id", "prepared_id")
            if not who and job:
                who = job.owner_id
    if job and job.workspace_id != ws.pk:
        job = None
    return Work(
        key,
        obj.pk,
        number,
        state,
        path,
        v,
        tuple(roles),
        who,
        moment(deadline),
        job.pk if job else None,
        job.number if job else "",
        review,
        excluded,
        label,
        bound,
        allocation,
        revisions,
    )


def fetch(ws, key, ids, now, people, *, existing=None):
    if not catalogue()[key].tracked(ws):
        return
    if key in EXCHANGE or key == "officetransfer":
        from .exchange import exchange_work

        yield from exchange_work(ws, {key: ids})
        return
    if key == "fees":
        from .derived import delivery_fees

        yield from delivery_fees(ws, ids)
        return
    rows = query(ws, key)
    if ids is not None:
        rows = rows.filter(pk__in=ids)
    from itertools import islice

    items = rows.order_by("pk").iterator(chunk_size=250)
    while part := list(islice(items, 250)):
        gaps = {}
        if key == "task":
            from ..teamwork.access import disqualified

            gaps = dict(disqualified(ws, part, {pk: p.role for pk, p in people.items()}))
        for obj in part:
            prior = existing.get((key, obj.pk)) if existing is not None else None
            if work := source(ws, key, obj, now, people, gaps=gaps, prior=prior):
                yield work


def one(ws, key, pk, now, people, *, prior=None):
    existing = {(key, pk): prior} if prior else None
    return next(fetch(ws, key, [pk], now, people, existing=existing), None)
