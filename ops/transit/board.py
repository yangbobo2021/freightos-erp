# SPDX-FileCopyrightText: 2026 yangbobo2021
import json

from django.utils import timezone

from ..access import LEADS
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import area, choice, code, count, instant, lines, location, number, proof, text
from ..boards.freight import MODES, amount_text, money
from ..controls.registers import REVIEW
from ..money import formatted
from ..tariff.books import CustomsBoard
from . import process
from .coverage import COVER, FILES, MOTION, MOVES, NOTE, PROGRAMS, ledger
from .models import TransitMovement
from .preparation import FORM, ROUTE, check, create, linked, plan

WHEN = [
    text("identifier", "消息或凭证编号|Message or record ID"),
    instant("at", "实际时间|Effective time"),
    proof(),
]
SEAL = {"ok": "相符|Matched", "difference": "异常|Difference", "exempt": "获准免施封|Exempt"}


def adjusting(r):
    return (
        r.state not in ("draft", "approved", "denied", "discharged", *process.FINAL)
        and not r.blocked
    )


def opened(r):
    return bool(process.available(r))


@register
class Movements(CustomsBoard):
    slug = FILES
    model = TransitMovement
    title = "转关与过境|Customs transit"
    noun = "转关业务|Transit movement"
    subtitle = "占用担保，交接转关资料，跟踪实际启运、到达、核卸、异常与担保核销。|Reserve coverage and track dispatch, arrival, unloading, exceptions and final acquittal."
    columns = [
        "业务|Movement",
        "本地号|LRN",
        "登记号|Authority ref",
        "区间|Route",
        "担保|Guarantee",
        "占用|Reserved",
        "到达期限|Due by",
        "状态|State",
        "异常|Incident",
    ]
    states = MOVES
    select = ("guarantee", "prior", "author__user", "reviewer__user", "settled_by__user")
    search = (
        "number",
        "reference",
        "mrn",
        "vehicle",
        "carrier",
        "guarantee__reference",
        "departure_office",
        "destination_office",
        "loads__shipment__number",
    )
    filters = {
        "shipment": "loads__shipment_id",
        "customer": "loads__shipment__customer_id",
        "consol": "loads__shipment__consol_id",
        "guarantee": "guarantee_id",
    }

    def row(self, r):
        g = r.guarantee
        return [
            link(r, FILES),
            r.reference,
            r.mrn,
            r.origin + " → " + r.destination,
            link(g, COVER, "reference"),
            formatted(r.balance, g.currency) + " " + g.currency,
            stamp(r.arrival_due),
            state(r.state, MOVES),
            label("暂停|Hold", "held") if r.blocked else "",
        ]

    def overview(self, q):
        active = q.exclude(state__in=process.FINAL)
        return page(
            metrics=[
                ("未结|Open", active.count()),
                (
                    "逾期未到|Overdue",
                    active.filter(arrived_at=None, arrival_due__lt=timezone.now()).count(),
                ),
                ("暂停|On hold", active.filter(blocked=True).count()),
            ]
        )

    def display(self, r):
        g = r.guarantee
        alerts = []
        if r.blocked:
            alerts.append(note(["转关暂停 · " + r.issue, "Transit held · " + r.issue], "warning"))
        if r.state not in process.FINAL and not r.arrived_at and r.arrival_due < timezone.now():
            alerts.append(
                note(
                    "已超过到达期限。请核实在途状态和后续处置。|Arrival overdue. Check current status and follow-up.",
                    "warning",
                )
            )
        if r.state == "discharged":
            alerts.append(
                note(
                    "已登记核销通知，仍须核实担保结算。|Discharge recorded. Verify actual guarantee release."
                )
            )
        events = list(r.events.select_related("actor__user"))
        return page(
            group(
                "监管资料|Transit",
                list(zip(self.columns, self.row(r), strict=True))
                + [
                    ("程序|Program", label(PROGRAMS[g.program])),
                    ("申报类别|Procedure", r.procedure),
                    ("范围|Coverage", label(MOTION[r.phase])),
                    ("方式|Mode", label(MODES[r.mode])),
                    ("承运人|Carrier", r.carrier),
                    ("运输工具|Vehicle", r.vehicle),
                    ("启运关区|Departure office", r.departure_office),
                    ("原目的关区|Destination office", r.destination_office),
                    ("改线关区|Diversion", r.arrival_office),
                    ("封识|Seals", r.seals),
                    ("免施封|Exemption", r.exemption),
                    ("前序凭据|Predecessor", r.predecessor),
                    ("前次转关|Prior filing", link(r.prior, FILES) if r.prior_id else ""),
                    ("预计启运|Scheduled", stamp(r.start)),
                    ("许可|Authorized", stamp(r.authorized_at)),
                    ("已启运|Departed", stamp(r.departed_at)),
                    ("抵达|Reported", stamp(r.arrived_at)),
                    ("货物放行|Released", stamp(r.released_at)),
                    ("转关核销|Discharged", stamp(r.discharged_at)),
                    ("结算|Settled", stamp(r.waived_at)),
                ],
            ),
            group(
                "担保依据与独立核验|Exposure and verification",
                [
                    ("持有人|Holder", g.holder),
                    ("起始占用|Initial", formatted(r.amount, g.currency)),
                    ("追偿未恢复|Outstanding calls", formatted(r.claimed, g.currency)),
                    ("测算依据|Basis", r.basis),
                    ("经办|Author", r.author.user.username),
                    ("委托凭证|Evidence", r.evidence),
                    ("复核|Reviewer", r.reviewer.user.username if r.reviewer_id else ""),
                    ("结论|Decision", r.decision),
                    ("撤回|Withdrawal", r.reason),
                    ("核销|Verifier", r.settled_by.user.username if r.settled_by_id else ""),
                    ("结算凭据|Settlement", r.settlement),
                    ("SHA-256", r.digest),
                ],
            ),
            table(
                "途中关区|Transit offices",
                ["顺序|Sequence", "地点|Place", "关区|Office"],
                [[i, o["location"], o["office"]] for i, o in enumerate(r.stops, 1)],
            )
            if r.stops
            else None,
            table(
                "逐票数量|Consignments",
                [
                    "单票|Shipment",
                    "原始件数|Declared",
                    "原始 kg|Declared kg",
                    "实收件数|Received",
                    "实收 kg|Received kg",
                    "说明|Difference",
                ],
                [
                    [
                        external(c.shipment, "shipments"),
                        c.packages,
                        amount_text(c.weight),
                        c.received if c.received is not None else "",
                        amount_text(c.gross),
                        c.difference,
                    ]
                    for c in linked(r)
                ],
            ),
            table(
                "办理历程|History",
                [
                    "实际时间|Time",
                    "动作|Event",
                    "关区|Office",
                    "编号|Message",
                    "参考号|Reference",
                    "经办|Actor",
                    "凭证|Evidence",
                    "处理|Details",
                ],
                [
                    [
                        stamp(e.at),
                        label(process.EVENTS[e.kind]),
                        e.office,
                        e.identifier,
                        e.reference,
                        e.actor.user.username,
                        e.evidence,
                        label(SEAL[e.detail["condition"]])
                        if e.kind == "tally"
                        else " · ".join(
                            f"{k} {v}" for k, v in e.detail.items() if isinstance(v, (str, int))
                        ),
                    ]
                    for e in reversed(events)
                ],
            ),
            ledger(r.postings.all()),
            notes=alerts,
            extra=dict(
                state=r.state,
                mrn=r.mrn,
                blocked=r.blocked,
                held=formatted(r.balance, g.currency),
                called=formatted(r.claimed, g.currency),
                events=[x.kind for x in events],
            ),
        )

    def downloads(self, r):
        if r.blocked or r.state in ("draft", "denied", "rejected", "void"):
            return {}
        return dict(handoff=("转关交接资料|Transit hand-off", r.number + "-transit.json"))

    def download(self, r, key):
        check(r)
        data = r.snapshot.copy()
        data["loads"] = [{k: v for k, v in x.items() if k != "customer_id"} for x in data["loads"]]
        return json.dumps(
            dict(purpose="portfold.transit.handover.v1", reviewed=data, source_digest=r.digest),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        ).encode(), "application/json"

    @command(
        "plan", "比选担保|Find guarantee", ROUTE, create=True, preview=True, style="ai", help=NOTE
    )
    def plan(self, r, d):
        return plan(self, d)

    @command("new", "建立转关|New transit", FORM, create=True)
    def new(self, r, d):
        created = create(self, d)
        process.task(self, created)
        return created

    @command(
        "review",
        "复核并占用担保|Review and reserve",
        [choice("decision", "决定|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        process.review(self, r, d)

    def events(self, r):
        return [
            choice(
                "kind",
                "事件|Event",
                {
                    k: process.EVENTS[k]
                    for k in process.available(r)
                    if self.req.member.role in LEADS or k not in ("resume", "divert")
                },
            ),
            code("office", "办理关区|Office"),
            code("reference", "外部登记号或批准号|Authority reference", 100),
            location("destination", "新目的地点（改线）|New place for diversion", required=False),
            *WHEN,
        ]

    @command("event", "登记转关事件|Record event", "events", when=opened, style="primary")
    def event(self, r, d):
        process.event(self, r, d)

    @command(
        "verify",
        "独立核实许可|Verify permission",
        WHEN,
        roles=LEADS,
        when=lambda r: not r.blocked and r.state in ("permit", "permission"),
        style="primary",
    )
    def verify(self, r, d):
        process.verify(self, r, d)

    def breakdown(self, r):
        loads = list(linked(r))
        return [
            choice("condition", "封识情况|Seal condition", SEAL),
            lines(
                "items",
                "核卸|Unloading remarks",
                [
                    choice("load", "单票|Shipment", {str(x.pk): x.shipment.number for x in loads}),
                    count("received", "实到件数|Pieces", lo=0),
                    number("gross", "实到公斤|Gross kg", lo="0"),
                    text("difference", "差异说明|Differences", 300, False),
                ],
                hi=150,
                default=[
                    dict(load=str(x.pk), received=x.packages, gross=amount_text(x.weight))
                    for x in loads
                ],
            ),
            *WHEN,
        ]

    @command(
        "tally",
        "核对卸货|Report unloading",
        "breakdown",
        when=lambda r: r.state == "unloading" and not r.blocked,
        style="primary",
    )
    def tally(self, r, d):
        process.tally(self, r, d)

    @command(
        "adjust",
        "调整核定占用|Adjust exposure",
        [money("amount", "调整后的额度|New reservation"), *WHEN],
        when=adjusting,
        roles=LEADS,
    )
    def adjust(self, r, d):
        process.amount_change(self, r, d)

    @command(
        "cancel",
        "核实撤回|Verify withdrawal",
        WHEN,
        roles=LEADS,
        when=lambda r: not r.departed_at and not r.blocked and r.state not in process.FINAL,
        help="请先核对撤销和担保退回凭据。|Confirm external invalidation and actual release of the guarantee before proceeding.",
    )
    def cancel(self, r, d):
        process.cancel(self, r, d)

    @command(
        "settle",
        "核销担保|Verify acquittal",
        [
            money("called", "实际追偿|Amount called", lo="0", default="0"),
            area("claim", "追偿凭证|Claim evidence", 300),
            *WHEN,
        ],
        roles=LEADS,
        when=lambda r: r.state == "discharged" and not r.blocked,
        style="primary",
    )
    def settle(self, r, d):
        process.settle(self, r, d)

    @command(
        "restore",
        "按凭证恢复追偿额度|Restore called limit",
        [money("amount", "实际恢复金额|Amount reinstated"), *WHEN],
        roles=LEADS,
        when=lambda r: r.state == "closed" and r.claimed > 0,
    )
    def restore(self, r, d):
        process.restore(self, r, d)
