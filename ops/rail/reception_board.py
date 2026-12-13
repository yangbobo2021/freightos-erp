# SPDX-FileCopyrightText: 2026 yangbobo2021
import io
import json
import zipfile

from ..access import LEADS
from ..boards.base import command, group, label, link, page, register, stamp, state, table
from ..boards.forms import Lookup, choice, code, count, lines, pair, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import money
from ..models import Role
from ..road import proofs
from . import common as c
from . import delivery as d
from . import receiving as a
from .models import RailDelivery, RailLot, RailVariance
from .note_board import NoteActions
from .operation_board import FIELD, Operations, hop_lookup

NOTICE = (*c.OFFICE, Role.SERVICE)
LOT = Lookup(
    RailLot,
    ("mark", "box__code"),
    lambda x: x.mark + " · " + str(x.packages),
    lambda q, req, r: q.filter(order=r, reason=""),
)
TRACE = [
    *c.TRACE,
    text("authority", "领取、保管或责任凭据|Authority or custody ref", 200),
    text("place", "交接地点|Place of handover", 180),
]
BAD = count("damaged", "其中破损件数|Damaged pieces", 0, default=0)
ROWS = lines(
    "lines",
    "交接批次|Lots",
    [ref("lot", "货批|Lot", LOT), count("packages", "件数|Packages"), BAD],
    hi=500,
)
OBSERVED = lines(
    "lines",
    "全部到货批次|All inbound lots",
    [
        code("mark", "货批标记|Lot mark", 70),
        count("packages", "实到件数|Received pieces", 0),
        BAD,
        money("weight", "货物实重 kg|Observed gross kg", 0),
        text("seal", "实到封志|Observed seal", 40, False),
    ],
    hi=500,
)


def arrived(r):
    return r.state == "arrived"


class CountActions(Operations):
    @command(
        "variance",
        "登记实收差异|Record discrepancy",
        [hop_lookup("unload"), *c.TRACE, text("place", "暂存位置|Custody location", 180), OBSERVED],
        roles=FIELD,
        when=lambda r: (
            r.state == "present" and r.hops.filter(last__seq=r.current, state="arrived").exists()
        ),
    )
    def variance(self, r, data):
        return a.report(self, r, data)


def discrepancies(q):
    return table(
        "实收差异|Receiving differences",
        ["记录|Count", "委托|Order", "时间|Time", "凭证|Report", "状态|Status"],
        [
            [
                link(x, a.SLUG),
                link(x.hop.plan.order, c.BOOKINGS),
                stamp(x.at),
                x.reference,
                state(x.state, a.STATES),
            ]
            for x in q.select_related("hop__plan__order").order_by("-pk")
        ],
    )


def incoming(train):
    return discrepancies(RailVariance.objects.filter(hop__train=train))


@register
class Counts(c.RailBoard):
    model = RailVariance
    slug = a.SLUG
    title = "铁路实收差异|Rail discrepancies"
    noun = "实收核对|Count"
    subtitle = "从班列登记实际点收，区分短少、溢到、货损与封志异常。|Reconcile actual receipts with booked quantities and seals."
    states = a.STATES
    select = (
        "hop__plan__order",
        "hop__train",
        "hop__last__station",
        "author__user",
        "reviewer__user",
    )
    filters = {
        "shipment": "hop__plan__order__shipment_id",
        "container": "observations__lot__box_id",
        "train": "hop__train_id",
        "order": "hop__plan__order_id",
    }
    search = (
        "number",
        "reference",
        "report",
        "hop__train__service",
        "hop__plan__order__number",
        "observations__lot__mark",
    )
    columns = [
        "记录|Count",
        "班列|Train",
        "站点|Station",
        "委托|Booking",
        "时间|Time",
        "现场凭据|Report",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            c.train(r.hop.train),
            c.station(r.hop.last.station),
            link(r.hop.plan.order, c.BOOKINGS),
            stamp(r.at),
            r.reference,
            state(r.state, a.STATES),
        ]

    def display(self, r):
        return page(
            group(
                "到货点收|Receiving",
                [
                    ("班列|Service", c.train(r.hop.train)),
                    ("到货站|Station", c.station(r.hop.last.station)),
                    ("委托|Booking", link(r.hop.plan.order, c.BOOKINGS)),
                    ("点数时间|Count time", stamp(r.at)),
                    ("回执|Report", r.reference),
                    ("责任方|Responsible party", r.counterparty),
                    ("暂存位置|Location", r.place),
                    ("处理凭据|Disposition", r.report),
                    ("处理时间|Resolved", stamp(r.settled_at)),
                ],
            ),
            table(
                "计划与实收|Booked vs received",
                [
                    "标记|Lot",
                    "应到|Booked",
                    "实收|Received",
                    "差异|Variance",
                    "破损|Damaged",
                    "应重 kg|Expected kg",
                    "实重 kg|Actual kg",
                    "应有封志|Seal",
                    "实到封志|Observed",
                ],
                [
                    [
                        x.lot.mark,
                        x.lot.packages,
                        x.packages,
                        x.packages - x.lot.packages,
                        x.damaged,
                        num(x.lot.weight),
                        num(x.weight),
                        x.lot.seal,
                        x.seal,
                    ]
                    for x in r.observations.select_related("lot").order_by("pk")
                ],
            ),
            c.decisions(r),
            extra=dict(state=r.state, train=r.hop.train_id),
        )

    @command(
        "review",
        "核对实收差异|Verify count",
        [
            choice("decision", "处理|Decision", a.DECISIONS),
            c.AT,
            text(
                "report",
                "责任认定、补正或溢货处置记录|Liability, correction or surplus handling",
                300,
            ),
            proof(),
        ],
        when=c.pending,
        roles=LEADS,
        style="primary",
    )
    def review(self, r, data):
        a.review(self, r, data)


def distribution(order):
    rows = [discrepancies(RailVariance.objects.filter(hop__plan__order=order))]
    if order.state not in ("arrived", "done"):
        return rows
    balances = d.balances(order)
    rows.extend(
        [
            table(
                "到货与提货余量 · 件|Receipts and collections · pieces",
                [
                    "批次|Lot",
                    "应到|Booked",
                    "实收|Counted",
                    "溢到隔离|Surplus",
                    "短少|Short",
                    "待提|Available",
                    "待提破损|Damaged available",
                    "拒收暂存|Refused",
                    "已提|Collected",
                    "已交回|Returned",
                ],
                [
                    [
                        x.lot.mark,
                        x.lot.packages,
                        x.observed.total,
                        max(0, x.observed.total - x.lot.packages),
                        max(0, x.lot.packages - x.observed.total),
                        x.available.total,
                        x.available.damaged,
                        x.held.total,
                        x.collected.total,
                        x.returned.total,
                    ]
                    for x in balances.values()
                ],
            ),
            table(
                "通知与交接|Notices and handovers",
                [
                    "回执|Receipt",
                    "时间|Actual",
                    "业务|Action",
                    "凭证号|Reference",
                    "对方|Party",
                    "地点|Place",
                    "经办人|Operator",
                ],
                [
                    [
                        link(x, d.SLUG),
                        stamp(x.at),
                        label(d.ACTIONS[x.kind]),
                        x.reference,
                        x.counterparty,
                        x.place,
                        x.actor.user.username,
                    ]
                    for x in order.receipts.select_related("actor__user")
                    .defer("signature", "photo")
                    .order_by("-pk")
                ],
            ),
        ]
    )
    return rows


class ReceiptActions(NoteActions):
    @command(
        "notify",
        "登记到货通知|Record arrival notice",
        [choice("channel", "方式|Channel", d.CHANNELS), *TRACE],
        roles=NOTICE,
        when=arrived,
        style="primary",
        help="登记实际通知时间与回执，系统不会向外发送。|Log actual communications. No outbound message.",
    )
    def notify(self, r, data):
        d.notify(self, r, data)

    @command(
        "collect",
        "登记提货|Collect freight",
        [ROWS, *TRACE, *proofs.CAPTURE],
        roles=FIELD,
        when=arrived,
        style="primary",
    )
    def collect(self, r, data):
        d.distribute(self, r, "take", data)

    @command(
        "refuse",
        "拒收暂存|Record refusal",
        [ROWS, *TRACE, *proofs.CAPTURE],
        roles=FIELD,
        when=arrived,
    )
    def refuse(self, r, data):
        d.distribute(self, r, "refuse", data)

    @command(
        "resolve",
        "处理拒收暂存|Resolve refusal",
        [
            choice("action", "决定|Disposition", {k: d.ACTIONS[k] for k in ("restore", "return")}),
            ROWS,
            *TRACE,
        ],
        roles=LEADS,
        when=lambda r: arrived(r) and r.receipts.filter(kind="refuse").exists(),
    )
    def resolve(self, r, data):
        d.distribute(self, r, data["action"], data)

    @command("settle", "复核交付差异|Reconcile delivery", TRACE, roles=LEADS, when=arrived)
    def settle(self, r, data):
        d.settle(self, r, data)


def copy(r):
    return [
        group(
            "交接与授权|Handover particulars",
            [
                ("铁路委托|Order", link(r.order, c.BOOKINGS)),
                ("业务|Action", label(d.ACTIONS[r.kind])),
                ("时间|At", stamp(r.at)),
                ("通知方式|Channel", label(d.CHANNELS[r.channel]) if r.channel else ""),
                ("凭证|Ref", r.reference),
                ("对方|Counterparty", r.counterparty),
                ("地点|Place", r.place),
                ("授权或责任|Authority", r.authority),
                ("经办人|Operator", r.actor.user.username),
                ("依据|Evidence", r.evidence),
                ("签名摘要|Signature digest", r.signed_hash),
                ("照片摘要|Photo digest", r.photo_hash),
            ],
        ),
        table(
            "货批|Lots",
            ["货批|Lot", "件数|Pieces", "其中破损|Damaged"],
            [
                [x.lot.mark, x.packages, x.damaged]
                for x in r.lines.select_related("lot").order_by("pk")
            ],
        ),
    ]


@register
class Pickup(c.RailBoard):
    model = RailDelivery
    slug = d.SLUG
    title = "铁路提货回执|Rail delivery receipts"
    noun = "交接回执|Receipt"
    subtitle = "核对通知、分批签收、拒收暂存与差异处理。|Review notices, collections, held freight and disposition."
    select = ("order__shipment", "actor__user")
    search = (
        "number",
        "reference",
        "order__number",
        "order__shipment__number",
        "counterparty",
        "lines__lot__mark",
    )
    filters = {
        "shipment": "order__shipment_id",
        "order": "order_id",
        "container": "lines__lot__box_id",
        "customer": "order__shipment__customer_id",
    }
    columns = [
        "回执|Receipt",
        "业务|Action",
        "委托|Booking",
        "时间|Actual",
        "对方|Party",
        "凭证|Reference",
        "地点|Site",
    ]

    def query(self):
        return super().query().defer("photo", "signature")

    def row(self, r):
        return [
            link(r, self.slug),
            label(d.ACTIONS[r.kind]),
            link(r.order, c.BOOKINGS),
            stamp(r.at),
            r.counterparty,
            r.reference,
            r.place,
        ]

    def display(self, r):
        body = copy(r)
        return page(
            *body,
            prints=[
                dict(
                    title=pair("铁路提货与交接|Rail freight handover"),
                    code=r.number,
                    sections=body,
                    footer=pair("按回执核对|Reconcile to original"),
                )
            ],
        )

    def downloads(self, r):
        if self.req.member.role in (*FIELD, Role.AUDITOR):
            return {"proof": ("下载回执包|Receipt archive", r.number + ".zip")}
        return {}

    def download(self, r, key):
        proofs.verify(r)
        data = {
            k: getattr(r, k)
            for k in (
                *d.META,
                "kind",
                "channel",
                "number",
                "signed_hash",
                "photo_hash",
                "authorised",
            )
        }
        data.update(
            at=r.at.isoformat(),
            actor=r.actor.user.username,
            order=r.order.number,
            lines=[
                dict(mark=x.lot.mark, packages=x.packages, damaged=x.damaged)
                for x in r.lines.select_related("lot")
            ],
        )
        files = {"receipt.json": json.dumps(data, ensure_ascii=False, indent=2).encode()}
        if r.signature:
            files["signature.png"] = bytes(r.signature)
        if r.photo:
            files["photo.jpg" if r.mime == "image/jpeg" else "photo.png"] = bytes(r.photo)
        contents = io.BytesIO()
        with zipfile.ZipFile(contents, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for name, blob in files.items():
                z.writestr(name, blob)
            z.writestr(
                "SHA256SUMS",
                "".join(proofs.digest(data) + "  " + name + "\n" for name, data in files.items()),
            )
        return contents.getvalue(), "application/zip"
