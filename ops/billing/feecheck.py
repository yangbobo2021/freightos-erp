# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One answer per job and side, including jobs absent from the charge ledger."""

from dataclasses import dataclass

from django.db.models import Count, F, Max, Q
from rest_framework.exceptions import ValidationError

from ..models import Charge, Stage
from .models import BillLine, FeeBasis

SIDES = ("AR", "AP")
SIGNED = (Stage.DELIVERED, Stage.CLOSED)
POLICY = {"warn": (), "ar": ("AR",), "both": SIDES}
EXCEPTIONS = {"AR": ("waived", "combined"), "AP": ("internal", "direct", "combined")}
IDENTITY = (
    "customer_id",
    "quote_id",
    "consol_id",
    "mode",
    "direction",
    "origin",
    "destination",
    "category",
    "equipment",
    "quantity",
    "incoterm",
    "hbl",
    "reference",
    "direct",
    "goods",
    "shipper",
    "consignee",
    "packages",
    "weight",
    "volume",
)


def eligible(job):
    if job.stage in (*SIGNED, Stage.UNDELIVERED):
        return True
    if job.stage not in (Stage.ARRIVED, Stage.CLEARED, Stage.RELEASED):
        return False
    from ..carriage.outturn import case
    from ..carriage.undelivered import zero

    record = case(job)
    return bool(record and zero(record.basis))


def anchors(ws, job, side):
    match = Q(charge__shipment__customer_id=job.customer_id)
    if side == "AP" and job.consol_id:
        match |= Q(charge__shipment__consol_id=job.consol_id)
    return (
        BillLine.objects.filter(
            match,
            workspace=ws,
            reserved=True,
            bill__workspace=ws,
            bill__state="issued",
            bill__edition=F("edition"),
            bill__direction=side,
            charge__workspace=ws,
            charge__direction=side,
            charge__shipment__workspace=ws,
            charge__pass_through=False,
            charge__state__in=("invoiced", "paid"),
        )
        .exclude(charge__shipment_id=job.pk)
        .exclude(charge__shipment__stage=Stage.CANCELLED)
        .select_related("bill", "charge__shipment")
        .order_by("-bill__issue_on", "-pk")
    )


def link(line):
    c, b = line.charge, line.bill
    return dict(
        id=line.pk,
        bill=b.pk,
        number=b.number,
        edition=b.edition,
        reference=b.reference,
        issue_on=b.issue_on.isoformat(),
        shipment=c.shipment_id,
        job=c.shipment.number,
        customer=c.shipment.customer_id,
        consol=c.shipment.consol_id,
        fee=c.pk,
        code=c.number,
        party=c.party,
        item=c.item,
        amount=str(c.amount),
        currency=c.currency,
    )


def snapshot(job, history, source):
    # Payments on the linked invoice do not change the approved charge.
    # A credit, replacement, different customer or new fee trail does.
    return dict(
        job={key: str(getattr(job, key)) for key in IDENTITY},
        trail=history,
        source=link(source) if source else None,
    )


def valid(job, side, anchor):
    c, b = anchor.charge, anchor.bill
    return (
        anchor.reserved
        and c.shipment_id
        and c.shipment_id != job.pk
        and c.shipment.stage != Stage.CANCELLED
        and not c.pass_through
        and b.direction == c.direction == side
        and b.state == "issued"
        and anchor.edition == b.edition
        and c.state in ("invoiced", "paid")
        and (
            c.shipment.customer_id == job.customer_id
            or (side == "AP" and job.consol_id and c.shipment.consol_id == job.consol_id)
        )
    )


@dataclass(frozen=True)
class Side:
    state: str
    count: int
    estimates: int
    trail: int
    basis: FeeBasis | None
    current: bool

    @property
    def covered(self):
        return self.count > 0 or self.state in ("waived", "direct", "internal", "combined")

    @property
    def pending(self):
        return bool(self.basis and self.basis.state == "pending")

    @property
    def stale(self):
        return bool(self.basis and not self.current)

    def data(self):
        return dict(
            state=self.state,
            count=self.count,
            estimates=self.estimates,
            covered=self.covered,
            pending=self.pending,
            stale=self.stale,
            basis=self.basis_id,
        )

    @property
    def basis_id(self):
        return self.basis.pk if self.basis else None


def side_for(job, side, counts, basis):
    trail, n, estimates = counts
    ok = False
    if basis is not None and not n:
        attached = not basis.anchor_id or valid(job, side, basis.anchor)
        ok = bool(attached and basis.facts == snapshot(job, trail, basis.anchor))
    if n:
        state = "estimated" if n == estimates else "mixed" if estimates else "posted"
    elif not basis:
        state = "missing"
    elif not ok:
        state = "stale"
    elif basis.state == "pending":
        state = "review"
    else:
        state = basis.kind
    return Side(state, n, estimates, trail, basis, ok)


def assess(ws, jobs):
    """Two set queries for a batch. A void fee is evidence of change, never of revenue."""
    ids = [j.pk for j in jobs]
    charges = (
        Charge.objects.filter(workspace=ws, shipment_id__in=ids, pass_through=False)
        .values("shipment_id", "direction")
        .order_by()
        .annotate(
            last=Max("pk"),
            n=Count("pk", filter=~Q(state="void")),
            estimates=Count("pk", filter=Q(state="estimated")),
        )
    )
    counts = {
        (r["shipment_id"], r["direction"]): (r["last"], r["n"], r["estimates"]) for r in charges
    }
    bases = FeeBasis.objects.filter(
        workspace=ws, shipment_id__in=ids, state__in=("pending", "approved")
    ).select_related("anchor__charge__shipment", "anchor__bill")
    active = {(v.shipment_id, v.direction): v for v in bases}
    return {
        j.pk: {
            s: side_for(j, s, counts.get((j.pk, s), (0, 0, 0)), active.get((j.pk, s)))
            for s in SIDES
        }
        for j in jobs
    }


def status(ws, job):
    return assess(ws, [job])[job.pk]


def gaps(sides):
    return [s for s in SIDES if not sides[s].covered]


def actionable(job, sides):
    """The agenda and the responsibility ledger share one definition of a live gap."""
    from ..models import Stage

    return [
        s
        for s in gaps(sides)
        if not sides[s].pending
        and (job.stage == Stage.DELIVERED or job.stage in Stage.concluded() and sides[s].stale)
    ]


def overview(ws, sides):
    missing = gaps(sides)
    return dict(
        policy=ws.fee_policy,
        missing=missing,
        required=[s for s in missing if s in POLICY[ws.fee_policy]],
        sides={key: value.data() for key, value in sides.items()},
    )


def enforce(job):
    ws = job.workspace
    if ws.fee_policy == "warn":
        return
    sides = status(ws, job)
    if not sides["AR"].covered:
        raise ValidationError("应收缺少费用或已复核的计费依据。")
    if ws.fee_policy == "both" and not sides["AP"].covered:
        raise ValidationError("应付缺少费用或已复核的计费依据。")
