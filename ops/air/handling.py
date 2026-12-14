# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Custody checkpoints. Events are separate from shipment milestones and require evidence."""

from datetime import timedelta

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import command, label, link, register, state, table
from ..boards.forms import choice, count, flag, instant, lines, proof
from ..freight import verify_cargo
from ..localization import message as localized
from . import station
from .bookings import BookingBoard, next_hop
from .common import FIELDS, GROUND, INCIDENTS, PLANNING, Amount, demand, task
from .files import verify_party
from .incidents import STATES as CASE_STATES
from .incidents import report
from .models import AirIncident, Packing
from .planner import active_hops, clear_time, log_event, touch
from .units import allocate, open_loads, packing_form, plan_packing, remove_packing, selection


def at_stage(order, stage):
    if order.state not in ("confirmed", "travelling"):
        return False
    hop = next_hop(order)
    return bool(hop and hop.state == stage)


def packable(order):
    return (
        at_stage(order, "planned")
        and not order.review
        and not next_hop(order).packing.filter(active=True).exists()
    )


def packed(order):
    return (at_stage(order, "planned") or at_stage(order, "accepted")) and next_hop(
        order
    ).packing.filter(active=True).exists()


def tally_template(hop):
    items = open_loads(hop)
    return [
        lines(
            "tallies",
            "逐单理货|Tally by waybill",
            [
                selection(hop),
                count("pieces", "实到件数|Pieces in", 0),
                choice(
                    "condition",
                    "外观与交接|Condition",
                    {
                        "ok": "正常|Good",
                        "damage": "货损|Damage",
                        "irregular": "其他差异|Other discrepancy",
                    },
                    default="ok",
                ),
                count("affected", "受损或异常件数|Affected pieces", 0, default=0),
            ],
            hi=300,
            default=[
                {"load": k, "pieces": row.pieces, "condition": "ok", "affected": 0}
                for k, row in items.items()
            ],
        ),
        instant("at", "实到时间|Actual arrival"),
        proof("到货与地服交接凭据|Arrival and handling reference"),
    ]


def mark_unviable(req, order, hop):
    following = next_hop(order)
    if not following or following.depart or order.review:
        return
    f = following.flight
    at = clear_time(hop)
    if (not following.partner and f.cutoff and at > f.cutoff) or f.depart - at < timedelta(
        minutes=order.min_transfer
    ):
        log_event(req, order, "change", f"{hop.flight.code} → {f.code}", review=True)
        for item in open_loads(hop).values():
            task(
                req,
                item.house.shipment,
                "复核实际到货后的转机衔接 · " + order.number,
                f"{hop.flight.code} → {f.code} · 实际到货与下一航段的衔接时间不足，请核对后改配。",
                f"flight-{order.pk}-{f.pk}-actual",
            )


def verify_load(hop, at, point="load", *, receipt=None):
    from ..advance.guards import guard as advance

    checked = set()
    demand(hop.flight.state == "scheduled", "航班不可用。")
    from ..controls.service import guard
    from ..operator_hooks import customs_release

    external = receipt is not None or (point == "depart" and station.check(hop))
    parts = hop.packing.filter(active=True)
    for load in open_loads(hop).values():
        h = load.house
        from ..carriage.guards import first_handover

        first_handover(h.shipment, at)
        demand(h.reviewed_at, localized("请先在航空档案中复核运单 {0}。", h.label))
        guard(h.shipment, day=timezone.localdate(at))
        customs_release(h.shipment, "export", at, before_load=point == "load")
        advance(h.shipment, point, at, checked)
        if point == "depart":
            from ..operator_hooks import transit_gate

            transit_gate(h.shipment, "depart", at)
        from . import disclosure

        verify_party(h, disclosure.local_day(h.shipment, at))
        disclosure.guard(h, point, at)
        from ..dossiers.declaration import checkpoint

        checkpoint(h.shipment, at, depart=point == "depart")
        verify_cargo(h.shipment)
        if not external:
            demand(
                Amount.total(parts.filter(load=load)) == Amount.of(load), "请先完成本段配载核对。"
            )
    if receipt is not None:
        demand(not parts.exists() and not station.current(hop), "本段已有地勤收运或本地配载。")


@register
class Bookings(BookingBoard):
    def handling(self, r, segments):
        packs = (
            Packing.objects.filter(hop__booking=r, active=True)
            .select_related("hop__flight", "load__house", "unit")
            .order_by("hop__sequence", "id")
        )
        incidents = AirIncident.objects.filter(hop__booking=r).select_related(
            "house", "hop__flight"
        )
        return [
            station.section(r),
            table(
                "配载记录|Build-up",
                ["航班|Flight", "分单|House", "集装器|ULD", "货量|Freight", "凭据|Receipt"],
                [
                    [
                        p.hop.flight.code,
                        p.load.house.label,
                        link(p.unit, "air-units", "code") if p.unit else label("散装|Loose"),
                        Amount.of(p).show(),
                        p.receipt,
                    ]
                    for p in packs
                ],
            ),
            table(
                "到货差异及补运|Exceptions",
                [
                    "编号|Case",
                    "航班|Flight",
                    "分单|House",
                    "事件|Type",
                    "件数|Pieces",
                    "状态|Status",
                ],
                [
                    [
                        link(i, "air-incidents"),
                        i.hop.flight.code,
                        i.house.label,
                        label(INCIDENTS[i.kind]),
                        i.pieces,
                        state(i.state, CASE_STATES),
                    ]
                    for i in incidents
                ],
            ),
            table(
                "理货记录|Tallies",
                [
                    "航班|Flight",
                    "运单|Waybill",
                    "应到|Expected",
                    "实到|Received",
                    "另有异常|Affected",
                ],
                [
                    [h.flight.code, t["house"], t["expected"], t["pieces"], t["affected"]]
                    for h in segments
                    for t in h.tallies
                ],
            ),
            table(
                "交接依据|Custody references",
                [
                    "航班|Flight",
                    "收运|Acceptance",
                    "起飞|Uplift",
                    "到达|Arrival",
                    "核对|Reconciled",
                ],
                [
                    [h.flight.code, h.acceptance, h.lift, h.receipt, h.resolution]
                    for h in segments
                    if h.accepted
                ],
            ),
        ]

    def handler_fields(self, r):
        return station.fields(next_hop(r))

    @command(
        "station",
        "登记地勤回执|Record handler receipt",
        "handler_fields",
        roles=GROUND,
        when=packable,
        style="primary",
        help="适用于地勤或货站负责配载的航段。只登记已经实际收运的货物。|For sectors built up by an external handler. Record only freight already accepted.",
    )
    def station(self, r, d):
        self.accept_freight(r, d, external=True)

    @command(
        "withdraw",
        "撤销地勤收运|Withdraw handler receipt",
        [proof("地勤撤销回执或更正依据|Cancellation or correction reference")],
        roles=GROUND,
        when=lambda r: at_stage(r, "accepted") and bool(station.current(next_hop(r))),
        style="danger",
    )
    def withdraw(self, r, d):
        station.withdraw(self, next_hop(r), d["evidence"])

    @command(
        "propose",
        "建议配载|Suggest allocation",
        [flag("loose", "允许未指定集装器的货物散装|Allow loose freight where eligible", True)],
        roles=GROUND,
        when=packable,
        style="ai",
        preview=True,
    )
    def propose(self, r, d):
        return plan_packing(next_hop(r), d["loose"])

    def pack_fields(self, r):
        return packing_form(next_hop(r))

    @command(
        "pack",
        "登记配载|Record build-up",
        "pack_fields",
        roles=GROUND,
        when=packable,
        style="primary",
    )
    def pack(self, r, d):
        allocate(self, next_hop(r), d)

    @command(
        "unpack",
        "撤回配载|Undo build-up",
        [proof("地服撤销确认|Handler confirmation")],
        roles=GROUND,
        when=packed,
        style="danger",
    )
    def unpack(self, r, d):
        remove_packing(self.req, next_hop(r), d["evidence"])
        log_event(self.req, r, "unpack", d["evidence"])

    def offload_fields(self, r):
        return [
            selection(next_hop(r)),
            *FIELDS,
            instant("at", "短装时间|Offload time"),
            proof("短装凭据|Short shipment evidence"),
        ]

    @command(
        "offload",
        "登记短装|Record short shipment",
        "offload_fields",
        roles=GROUND,
        when=lambda r: packable(r) and r.state == "confirmed",
        help="登记首段未装部分，释放相应余量并生成补运跟进。整票未装请按承运回执改配或取消。|Release part of the first sector and open a recovery case. Rebook or cancel a fully offloaded booking.",
    )
    def offload(self, r, d):
        hop = next_hop(r)
        demand(d["at"] <= timezone.now(), "短装时刻不能在未来。")
        item = open_loads(hop)[d["load"]]
        missing = Amount.of(d)
        left = Amount.of(item).split(missing)
        new_total = Amount.of(r).split(missing)
        demand(new_total.pieces, "本次订舱仍需保留部分货物，整批未装请办理改配或取消。")
        incident = report(
            self, hop, item.house, "offload", missing.pieces, d["evidence"], d["at"], missing
        )
        revise(item, **left.data())
        log_event(self.req, r, "short", d["evidence"], **new_total.data())
        touch([h.flight for h in active_hops(r)])
        revise(r.file)
        return "air-incidents", incident

    @command(
        "receive",
        "登记收运|Accept freight",
        [instant("at", "收运时间|Accepted at"), proof("收运凭据|Acceptance receipt")],
        roles=GROUND,
        when=lambda r: not r.review and at_stage(r, "planned") and packed(r),
        style="primary",
    )
    def receive(self, r, d):
        self.accept_freight(r, d, external=False)

    def accept_freight(self, r, d, *, external):
        hop = next_hop(r)
        at = d["at"]
        demand(at <= timezone.now(), "实际收运不能在未来。")
        verify_load(hop, at, receipt=d if external else None)
        if hop.sequence > 1:
            prev = active_hops(r)[hop.sequence - 2]
            demand(at >= clear_time(prev), "本段收运不得早于前段货物交接。")
        if external:
            station.record(self, hop, d)
        revise(hop, state="accepted", accepted=at, acceptance=d["evidence"])

    @command(
        "depart",
        "登记航段起飞|Record uplift",
        [instant("at", "实际起飞|Actual departure"), proof("起飞凭据|Uplift evidence")],
        roles=PLANNING,
        when=lambda r: not r.review and at_stage(r, "accepted"),
        style="primary",
    )
    def depart(self, r, d):
        hop = next_hop(r)
        demand(hop.accepted <= d["at"] <= timezone.now(), "起飞时刻不能早于收运或晚于当前。")
        verify_load(hop, d["at"], "depart")
        demand(
            not hop.packing.filter(active=True, unit__isnull=False)
            .exclude(unit__state="sealed")
            .exists(),
            "请先核实所有在用集装器的封签。",
        )
        if hop.sequence > 1:
            prev = active_hops(r)[hop.sequence - 2]
            demand(
                d["at"] - clear_time(prev) >= timedelta(minutes=r.min_transfer),
                "实际衔接不足，请复核最新承运记录。",
            )
        revise(hop, state="departed", depart=d["at"], lift=d["evidence"])
        revise(r, state="travelling")
        revise(hop.flight)

    def arrive_fields(self, r):
        return tally_template(next_hop(r))

    @command(
        "arrive",
        "航段到货理货|Tally arrival",
        "arrive_fields",
        roles=GROUND,
        when=lambda r: at_stage(r, "departed"),
        style="primary",
        help="按运单登记实到件数。短少、多到与损坏会进入异常队列。|Record each house. Shortages, excess and damage create separate exceptions.",
    )
    def arrive(self, r, d):
        hop = next_hop(r)
        demand(hop.depart < d["at"] <= timezone.now(), "到达须在起飞之后且不晚于当前。")
        expected = open_loads(hop)
        from ..advance.guards import guard as advance

        checked = set()
        for load in expected.values():
            j = load.house.shipment
            if hop.flight.destination == j.destination:
                advance(j, "arrive", d["at"], checked)
        rows = []
        for row in d["tallies"]:
            load = expected.pop(row["load"], None)
            demand(load, "同一分单请合并理货。")
            delta = row["pieces"] - load.pieces
            if delta:
                report(
                    self,
                    hop,
                    load.house,
                    "short" if delta < 0 else "extra",
                    abs(delta),
                    d["evidence"],
                    d["at"],
                )
            count = row["affected"]
            demand(
                (row["condition"] == "ok" and not count)
                or (row["condition"] != "ok" and 0 < count <= row["pieces"]),
                "请核对异常件数与实到件数。",
            )
            if count:
                report(self, hop, load.house, row["condition"], count, d["evidence"], d["at"])
            rows.append({"house": load.house.label, "expected": load.pieces, **row})
        demand(not expected, "请逐单核对到货，未到请填 0 件。")
        revise(hop, state="arrived", arrive=d["at"], receipt=d["evidence"], tallies=rows)
        record_event(
            self.req,
            hop,
            "tally",
            r.number,
            flight=hop.flight.code,
            records=rows,
            evidence=d["evidence"],
        )

    @command(
        "handover",
        "核对本段交接|Reconcile sector",
        [proof("理货确认与交接凭据|Handling sign-off")],
        roles=GROUND,
        when=lambda r: at_stage(r, "arrived"),
        style="primary",
    )
    def handover(self, r, d):
        hop = next_hop(r)
        demand(
            not hop.incidents.filter(state="open").exclude(kind="offload").exists(),
            "请先解决本航段到货差异。",
        )
        revise(hop, state="completed", resolution=d["evidence"])
        if not next_hop(r):
            revise(r, state="arrived")
            revise(r.file)
        else:
            mark_unviable(self.req, r, hop)
