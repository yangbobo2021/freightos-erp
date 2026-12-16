# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep enquiries visible until another actionable sales obligation takes over."""

from ..access import LEADS, SALES
from ..semantics.rfq import STAGES
from .progress import project, records


def reminders(ctx):
    source = (
        records(ctx.ws)
        .exclude(state__in=("won", "archived"))
        .exclude(opportunity__phase__in=("won", "lost"))
    )
    for item in source.order_by("pk").iterator(chunk_size=400):
        row = project(item, ctx.instant, role=ctx.role)
        if not row["active"]:
            continue
        # Quote postings and opportunity follow-ups already have their own dated signals.
        if (
            row["owner"]
            and row["urgency"] != "late"
            and (
                row["clock"] == "sale"
                or row["stage"] in ("feedback", "accepted", "revise", "expired")
                and row["clock"] in ("feedback", "revision")
                and row["issued_at"]
            )
        ):
            continue
        stalled = not row["owner"]
        late = row["urgency"] == "late"
        label = STAGES[row["stage"]]
        if stalled:
            label = "询价待认领|Unassigned enquiry"
        elif row["clock"] == "reply":
            label = "询价待首响|First response due"
        reason = {
            "reply": "尚无已回复客户的凭据。|No customer-facing reply is on file.",
            "price": "仍未登记出具正式报价。|No issued quote has been recorded.",
            "follow": "已约定本次跟进时间。|A follow-up was promised.",
            "supplier": "尚有供应商未回价。|A supplier response is pending.",
        }.get(row["clock"], STAGES[row["stage"]])
        can_plan = item.state in ("new", "reviewed") and not item.edition
        yield ctx.signal(
            item,
            "mail",
            "sales",
            label,
            f"/rfqs/{item.pk}",
            reason,
            row["next_step"],
            title=item.subject,
            refs=[item.sender, row["origin"], row["destination"]],
            customer=row["customer_name"],
            owner=row["owner"],
            owner_roles=SALES,
            due=row["due"],
            priority=0 if late else 1 if stalled or row["urgency"] == "soon" or item.edition else 2,
            review=ctx.role in LEADS and (late or row.get("owner_missing", False)),
            **({"proposal": {"source": item.pk}} if can_plan else {}),
        )
