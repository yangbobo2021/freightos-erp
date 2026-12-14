# SPDX-FileCopyrightText: 2026 yangbobo2021

from ..access import COMMERCIAL, LEADS, SALES, record_event, revise
from ..boards.base import Board, command, external, group, label, link, note, page, register, state
from ..boards.forms import Lookup, proof, ref
from ..boards.freight import amount_text as fmt
from ..boards.freight import ensure, qty
from ..models import Stage
from ..movement import LANE_FIELDS
from .models import Draw, Quota
from .pools import DRAW_STATES, MEASURES, integer_units, route_table
from .space import Balance, draw, load, projection, release


def alternatives(q, req, r):
    job = r.shipment
    from django.db.models import Q

    return (
        q.filter(
            Q(customer=job.customer) | Q(customer=None),
            state="active",
            pool__state="active",
            category=job.category,
            pool__equipment=job.equipment,
            **{"pool__" + k: getattr(job, k) for k in LANE_FIELDS},
        )
        .exclude(pk=r.quota_id)
        .select_related("pool")
    )


TRANSFER = Lookup(
    Quota,
    ("number", "pool__number", "pool__carrier", "pool__reference"),
    lambda q: f"{q.number} · {q.pool.carrier} · {q.pool.start} → {q.pool.end}",
    alternatives,
)


def changeable(r):
    return r.state == "held" and r.shipment.stage in (Stage.DRAFT, Stage.BOOKED)


@register
class Draws(Board):
    module = "trade"
    slug = "draws"
    title = "运力占用|Capacity ledger"
    noun = "配额流水|Draw"
    subtitle = "检查预留、更换配额、核销和退还|Check, reassign and release space"
    model = Draw
    states = DRAW_STATES
    read = COMMERCIAL
    write = SALES
    select = ("plan", "shipment", "tariff__rate", "quota__pool")
    search = (
        "number",
        "plan__number",
        "shipment__number",
        "shipment__customer_name",
        "quota__number",
        "quota__pool__reference",
    )
    filters = {
        "customer": "shipment__customer_id",
        "shipment": "shipment_id",
        "quota": "quota_id",
        "pool": "quota__pool_id",
    }
    columns = (
        "占用|Draw",
        "协议|Quota",
        "客户|Customer",
        "业务单|Shipment",
        "数量|Amount",
        "首程|Departure",
        "状态|Status",
    )

    def row(self, r):
        return [
            link(r, self.slug),
            link(r.quota, "quotas"),
            r.shipment.customer_name,
            external(r.shipment, "shipments"),
            fmt(r.quantity),
            r.departure,
            state(r.state, DRAW_STATES),
        ]

    def display(self, r):
        return page(
            group(
                "预留凭证|Evidence",
                [
                    ("协议|Quota", link(r.quota, "quotas")),
                    ("承运分配|Carrier plan", link(r.plan, "capacity-plans") if r.plan_id else ""),
                    ("承运合同|Pool", link(r.quota.pool, "allotments")),
                    ("业务单|Shipment", external(r.shipment, "shipments")),
                    ("客户|Customer", r.shipment.customer_name),
                    ("价表|Tariff", external(r.tariff.rate, "rates") if r.tariff_id else ""),
                    ("计量|Measure", label(MEASURES[r.quota.pool.measure])),
                    ("原预留量|Original amount", r.basis["amount"]),
                    ("当前数量|Quantity", fmt(r.quantity)),
                    ("原计划出发|Scheduled departure", r.basis["departure"]),
                    ("预计交付|Estimated delivery", r.arrival),
                    ("实际出发|Actual departure", r.departure if r.state == "used" else ""),
                    ("占用凭据|Authority", r.evidence),
                    ("退还凭证|Release", r.release),
                ],
            ),
            route_table(r.basis),
            notes=[note("此处保留占用当时的日历和配额依据。|Snapshot as of reservation.")],
            extra={"basis": r.basis, "quantity": fmt(r.quantity), "state": r.state},
        )

    @command(
        "resize",
        "调整预留|Resize allocation",
        [qty("amount", "保留总量|New total"), proof("变更依据|Amendment")],
        when=changeable,
    )
    def resize(self, r, d):
        pool = r.quota.pool
        integer_units(pool, d["amount"])
        ensure(
            load(pool, r.shipment) <= d["amount"] <= Balance(pool, r).available(r.quota),
            "数量不足以覆盖单票，或超过可用额度。",
        )
        record_event(
            self.req, r, "reallocate", before=r.quantity, after=d["amount"], authority=d["evidence"]
        )
        revise(r, quantity=d["amount"])
        revise(r.shipment)

    @command(
        "release",
        "退还预留|Release hold",
        [proof("退还凭据|Authority")],
        roles=LEADS,
        style="danger",
        when=lambda r: (
            changeable(r)
            and r.shipment.stage == Stage.DRAFT
            and not r.tariff_id
            and not (r.shipment.quote_id and r.shipment.quote.contract_snapshot)
        ),
    )
    def free(self, r, d):
        release(self.req, r, d["evidence"])
        revise(r.shipment)

    @command(
        "move",
        "改用其他配额|Rebook allocation",
        [ref("quota", "可用协议|New agreement", TRANSFER), proof("改配依据|Authority")],
        roles=LEADS,
        when=changeable,
        help="原成交价、应收和应付保留。跨合同差额请在费用中另行处理。|Reassign capacity only. Reconcile any cost difference separately.",
    )
    def move(self, r, d):
        quota = d["quota"]
        job = r.shipment
        release(self.req, r, d["evidence"])
        fresh = draw(self.req, quota, job, projection(quota, job), d["evidence"])
        record_event(self.req, fresh, "transfer", previous=r.number, reason=d["evidence"])
        revise(job)
        return fresh
