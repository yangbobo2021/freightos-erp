# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..boards.base import command, group, label, stamp, table
from ..boards.forms import Lookup, code, count, lines, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from ..models import Role
from ..road.proofs import CAPTURE
from . import claim_board, receipts, variances
from . import common as c
from . import movements as m
from .load_board import LoadActions
from .models import RiverLoad, RiverLot, RiverMovement
from .notice_batch import BatchHandling

FIELD = (*c.OPS, Role.WAREHOUSE)
TRACE = [c.AT, c.REF, text("counterparty", "交接责任方|Counterparty", 140), proof()]
VISIT = [count("seq", "挂靠序号|Call", 1, 24), code("visit", "访问号|Visit ID", 100)]
SAIL = [*VISIT, code("lead", "主船号|Lead vessel ID", 50), *TRACE]
MEASURE = [
    count("packages", "货物件数|Packages", 0),
    qty("weight", "含箱总重 kg|Gross including tare kg", 0),
    code("seal", "封志|Seal", 40, False),
]
LOT = Lookup(
    RiverLot,
    ("mark", "code"),
    lambda x: x.mark + " · " + (x.code or num(x.gross) + " kg"),
    lambda q, req, r: q.filter(order=r, reason="", receipt_line__isnull=True) if r else q.none(),
)


def current(r):
    return m.active_call(r) if r.state in ("booked", "moving") else None


def waiting(r):
    x = current(r)
    return x and x.state == "accepted"


def present(r):
    x = current(r)
    return x and x.state == "arrived"


def transfer(loading):
    def available(q, req, r):
        x = current(r) if r else None
        if not x:
            return q.none()
        return m.handled(x, loading).filter(state="reserved" if loading else "loaded")

    records = Lookup(
        RiverLoad,
        ("lot__mark", "lot__order__number", "lot__code", "vessel__serial"),
        lambda i: i.lot.order.number + " · " + i.lot.mark + " · " + i.vessel.serial,
        available,
    )
    return [
        *VISIT,
        ref("load", "货批配载|Allocated lot", records),
        code("serial", "装载船号|Carrying craft", 50),
        code("box", "实箱号|Container", 11, False),
        *MEASURE,
        *TRACE,
    ]


def history(items):
    return table(
        "内河作业实绩|Handling log",
        [
            "凭据|Receipt",
            "发生时间|Actual",
            "站序|Call",
            "码头|Terminal",
            "操作|Action",
            "委托|Order",
            "货批|Lot",
            "船号|Vessel",
            "件数|Pcs",
            "含箱 kg|Gross kg",
            "责任方|Party",
            "参考|Reference",
            "依据|Evidence",
        ],
        [
            [
                e.number,
                stamp(e.at),
                e.call.seq,
                c.terminal(e.call.terminal),
                label(m.KINDS[e.kind]),
                c.order(e.load.lot.order) if e.load_id else "",
                e.facts.get("mark", ""),
                e.facts.get("serial", e.facts.get("lead", "")),
                e.facts.get("packages", ""),
                e.facts.get("weight", ""),
                e.counterparty,
                e.reference,
                e.evidence,
            ]
            for e in items
        ],
    )


def run_log(r):
    x = current(r)
    result = []
    if x:
        result.append(
            group(
                "当前挂靠|Next call",
                [
                    ("站序|Call", x.seq),
                    ("码头|Terminal", c.terminal(x.terminal)),
                    ("访问号|Visit", x.visit),
                    ("主船|Lead", c.craft(r.formation.lead)),
                    ("已靠泊|Alongside", stamp(x.arrived)),
                    ("待卸|To discharge", m.handled(x, False).exclude(state="unloaded").count()),
                    ("待装|To load", m.handled(x, True).filter(state="reserved").count()),
                ],
            )
        )
    if r.state in ("moving", "done"):
        result.append(claim_board.listing(load__hop__run=r))
        result.append(history(m.history(r)[:300]))
    return result


class Operations(BatchHandling):
    @command("arrive", "登记靠泊|Record arrival", SAIL, when=waiting, roles=FIELD, style="primary")
    def arrive(self, r, d):
        m.arrive(self, r, d)

    @command(
        "unload",
        "登记卸船|Discharge lot",
        transfer(False),
        when=present,
        roles=FIELD,
        style="primary",
    )
    def unload(self, r, d):
        m.exchange(self, r, d, False)

    @command(
        "variance",
        "登记卸船差异|Report discharge discrepancy",
        [*transfer(False), *claim_board.DETAILS],
        when=present,
        roles=FIELD,
        help="按卸船现场填报件重和当前封志，原委托保留。主管核准后再办理交接。|Report actual quantities and current seal. A supervisor reviews this before discharge.",
    )
    def variance(self, r, d):
        return variances.report(self, r, d)

    @command("load", "登记装船|Load lot", transfer(True), when=present, roles=FIELD)
    def load(self, r, d):
        m.exchange(self, r, d)

    @command("depart", "登记离泊|Record departure", SAIL, when=present, roles=FIELD)
    def depart(self, r, d):
        m.depart(self, r, d)


def order_log(r):
    if r.state not in ("planned", "moving", "stranded", "arrived", "done"):
        return []
    rows = (
        RiverMovement.objects.filter(load__lot__order=r)
        .select_related("load__lot__order", "call__terminal")
        .order_by("-at", "-pk")
    )
    return [
        claim_board.listing(load__lot__order=r),
        history(rows[:300]),
        table(
            "签收与接管|Proof of receipt",
            [
                "回执|Record",
                "实绩|Actual",
                "接管方|Receiver",
                "地点|Place",
                "参考号|Reference",
                "货批|Lots",
                "授权|Authority",
                "经办|Operator",
            ],
            [
                [
                    x.number,
                    stamp(x.at),
                    x.counterparty,
                    x.place,
                    x.reference,
                    " / ".join(y.lot.mark for y in x.lines.all()),
                    x.authority,
                    x.actor.user.username,
                ]
                for x in r.receipts.select_related("actor__user")
                .prefetch_related("lines__lot")
                .order_by("-pk")
            ],
        ),
    ]


class Handover(LoadActions):
    @command(
        "signoff",
        "登记驳运签收|Record handover",
        [
            lines(
                "lines", "签收货批|Received lots", [ref("lot", "货批|Lot", LOT), *MEASURE], hi=300
            ),
            *TRACE,
            text("authority", "领取或接管授权|Authority", 200),
            text("place", "接管地点|Location", 180),
            *CAPTURE,
        ],
        when=lambda r: r.state == "arrived",
        roles=FIELD,
        style="primary",
    )
    def signoff(self, r, d):
        receipts.accept(self, r, d)

    def downloads(self, r):
        items = super().downloads(r)
        if self.req.member.role in (*FIELD, Role.AUDITOR) and r.receipts.exists():
            items["receipts"] = ("驳运签收凭据|Barge handovers", r.number + "-receipts.zip")
        return items

    def download(self, r, key):
        if key == "receipts":
            return receipts.bundle(r)
        return super().download(r, key)
