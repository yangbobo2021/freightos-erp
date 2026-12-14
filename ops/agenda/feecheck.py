# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Group missing service fees once per delivered job. Keep independent reviews distinct."""

from django.db.models import Exists, OuterRef, Q

from ..billing.feecheck import POLICY, assess, gaps
from ..billing.models import FeeBasis
from ..metrics.query import chunks
from ..models import Shipment, Stage


def requests(ctx):
    ws = ctx.ws
    active = FeeBasis.objects.filter(workspace=ws)
    review = (
        active.filter(state="pending").exclude(applicant=ctx.req.member).select_related("shipment")
    )
    for x in review.order_by("pk").iterator():
        j = x.shipment
        yield ctx.signal(
            x,
            "basis-review",
            "money",
            "复核计费依据|Review billing basis",
            f"/shipments/{j.pk}?tab=charges",
            (f"{j.number} · {x.direction} · {j.customer_name}",) * 2,
            "核对约定、费用方向和所附凭据。|Check the agreement, side and supporting reference.",
            priority=1,
            review=True,
            refs=[j.number, j.customer_name, j.hbl, j.reference, x.direction],
        )

    # Old closed jobs are visible in reporting. Revisit one proactively only if a
    # formerly approved explanation is no longer supported by the live evidence.
    closed = Exists(active.filter(shipment_id=OuterRef("pk"), state="approved"))
    jobs = (
        Shipment.objects.filter(workspace=ws)
        .filter(Q(stage=Stage.DELIVERED) | Q(stage__in=Stage.concluded()) & closed)
        .order_by("pk")
        .defer("notes", "directory")
    )
    for rows in chunks(jobs.iterator()):
        checks = assess(ws, rows)
        for j in rows:
            sides = checks[j.pk]
            missing = [
                s
                for s in gaps(sides)
                if not sides[s].pending and (j.stage == Stage.DELIVERED or sides[s].stale)
            ]
            if not missing:
                continue
            names = " / ".join(missing)
            stale = any(sides[s].stale for s in missing)
            required = any(s in POLICY[ws.fee_policy] for s in missing)
            yield ctx.signal(
                j,
                "feecheck",
                "money",
                "计费依据已失效|Billing basis out of date"
                if stale
                else "核实签收后缺费|Check missing charges",
                f"/shipments/{j.pk}?tab=charges",
                (f"{j.customer_name} · {names} 待核", f"{j.customer_name} · Verify {names}"),
                "核对原始报价、承运委托和账单，确认应补费用或说明原因。|Check the quote, carrier order and bills. Record the missing charges or explain the exception.",
                priority=1 if required or stale else 2,
                refs=[j.hbl, j.reference, j.customer_name, *missing],
            )
