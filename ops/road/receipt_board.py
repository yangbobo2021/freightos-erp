# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Versioned handover evidence with print and authenticated export."""

from ..access import LEADS
from ..boards.base import command, group, link, note, page, register, stamp, state, table
from ..boards.forms import choice, proof, text
from ..models import Role
from . import cartage, routing
from . import common as c
from . import proofs as p
from .models import RoadReceipt

STATES = {
    "draft": "更正待核准|Correction pending",
    "active": "有效|Current",
    "replaced": "已替换|Superseded",
    "rejected": "未通过|Rejected",
}
ACCESS = (*c.INSPECT, Role.OPS, Role.SERVICE)


def related(r):
    return table(
        "交接回执|Handover receipts",
        [
            "凭据|Receipt",
            "站序|Stop",
            "批次件数|Pieces",
            "交接人|Counterparty",
            "回执号|Reference",
            "时间|At",
            "状态|State",
        ],
        [
            [
                link(x, p.PROOFS),
                x.event.stop.sequence,
                x.event.pieces,
                x.witness,
                x.reference,
                stamp(x.event.at),
                state(x.state, STATES),
            ]
            for x in RoadReceipt.objects.filter(event__stop__order=r)
            .defer("photo", "signature")
            .select_related("event__stop")
            .order_by("-pk")
        ],
    )


def record(r):
    e = r.event
    x = e.stop
    o = x.order
    return group(
        "交接记录|Handover record",
        [
            ("委托编号|Order", o.number),
            ("委托号|Reference", o.reference),
            ("运次|Trip", e.run.number),
            ("实际车牌|Registration", e.run.shift.power.registration),
            ("站序|Stop", x.sequence),
            ("场所|Site", x.place.code + " · " + x.place.name),
            ("地址|Address", x.place.address),
            ("作业|Operation", routing.STOPS[x.kind].split("|")),
            ("物品|Goods", o.goods),
            ("本批件数|Pieces", e.pieces),
            ("累计交接|Cumulative at stop", e.details.get("total", "")),
            ("原委托件数|Ordered quantity", o.packages),
            ("交接时间|Actual", stamp(e.at)),
            ("记录时间|Recorded", stamp(e.created_at)),
            ("现场回执号|Receipt", r.reference),
            ("交接人|Counterparty", r.witness),
            ("签名摘要|Signature SHA-256", r.signed_hash),
            ("照片摘要|Photo SHA-256", r.photo_hash),
        ],
    )


@register
class Receipts(c.RoadBoard):
    slug = p.PROOFS
    title = "回执与签收证明|Proofs of handover"
    subtitle = "查看每批签收证据，留存实交记录与核准更正。|Review each receipt and preserve its approved corrections."
    model = RoadReceipt
    states = STATES
    noun = "交接回执|Handover receipt"
    read = ACCESS
    select = (
        "event__stop__order",
        "event__stop__place",
        "event__run__shift__power",
        "previous",
        "author__user",
        "reviewer__user",
    )
    filters = {
        "run": "event__run_id",
        "order": "event__stop__order_id",
        "shipment": "event__stop__order__shipment_id",
        "customer": "event__stop__order__customer_id",
        "container": "event__stop__order__container_id",
    }
    search = (
        "number",
        "reference",
        "witness",
        "event__stop__order__number",
        "event__stop__order__reference",
        "event__run__number",
        "signed_hash",
        "photo_hash",
    )
    columns = [
        "凭据|Proof",
        "委托|Order",
        "站点|Site",
        "本批件数|Pcs",
        "接交人|Counterparty",
        "交接时间|Time",
        "复核|Review",
        "状态|Status",
    ]

    def query(self):
        return super().query().defer("photo", "signature", "previous__photo", "previous__signature")

    def row(self, r):
        e = r.event
        return [
            link(r, self.slug, hint=r.reference),
            link(e.stop.order, cartage.ORDERS),
            e.stop.place.code,
            e.pieces,
            r.witness,
            stamp(e.at),
            ["需复核", "Review"] if r.review_needed else "",
            state(r.state, self.states),
        ]

    def display(self, r):
        p.verify(r)
        valid = r.state == "active" and not r.review_needed
        e = r.event
        sections = [record(r)]
        notes = []
        if r.review_needed:
            notes.append(
                note(
                    "影像与其他交接记录重复，请核对来源。|Evidence matches another handover. Please investigate.",
                    "warning",
                )
            )
        if r.signature:
            sections.append(
                dict(title=["现场签名", "Signature"], proofImage=p.thumb(r.signature, True))
            )
        if r.photo:
            sections.append(
                dict(title=["现场照片", "Handover photo"], proofImage=p.thumb(r.photo, False))
            )
        title = (
            ["交货签收证明", "Proof of delivery"]
            if e.stop.kind == "drop"
            else ["提货证明", "Proof of pickup"]
        )
        if e.stop.kind == "return":
            title = ["返货交接证明", "Return receipt"]
        return page(
            *sections,
            group(
                "版本依据|Version record",
                [
                    ("原始事件|Event", e.number),
                    ("委托|Order", link(e.stop.order, cartage.ORDERS)),
                    (
                        "上一版本|Prior version",
                        link(r.previous, self.slug) if r.previous_id else "",
                    ),
                    ("原交接人|Original counterparty", e.witness),
                    ("原始回执号|Original reference", e.reference),
                    ("经办人|Filed by", r.author.user.username),
                    ("授权确认|Capture authorised", r.authorised),
                    ("依据|Evidence", r.evidence),
                    ("审核人|Reviewed by", r.reviewer.user.username if r.reviewer_id else ""),
                    ("结论|Decision", r.decision),
                ],
            ),
            table(
                "更正记录|Corrections",
                ["凭据|Proof", "回执|Reference", "状态|Status"],
                [
                    [link(x, self.slug), x.reference, state(x.state, self.states)]
                    for x in r.edits.defer("photo", "signature").order_by("-pk")
                ],
            ),
            notes=notes,
            prints=[
                dict(
                    title=title,
                    code=r.number,
                    barcode=r.number,
                    sections=sections,
                    footer=[
                        "仅限本批交接 · 打印件请核对有效版本",
                        "This handover only · verify current version",
                    ],
                )
            ]
            if valid
            else [],
            extra=dict(state=r.state, review=r.review_needed, quantity=e.pieces),
        )

    def downloads(self, r):
        return {
            "archive": ("原始证据包|Receipt archive", r.number + "-v" + str(r.version) + ".zip")
        }

    def download(self, r, key):
        return p.bundle(r)

    @command(
        "amend",
        "提交凭据更正|File correction",
        [
            text("reference", "核实回执号|Confirmed reference"),
            text("witness", "核实交接人|Confirmed counterparty"),
            *p.CAPTURE,
            proof("更正依据|Correction evidence"),
        ],
        roles=(*c.MOVES, Role.SERVICE),
        when=lambda r: r.state == "active",
        help="新版本独立保存影像。原始凭据和数量始终保留。|Evidence files are specific to each version. Original event and quantities are preserved.",
    )
    def amend(self, r, d):
        return p.create(self, r.event, d, r)

    @command(
        "review",
        "核准凭据|Review evidence",
        [
            choice(
                "decision",
                "核准决定|Decision",
                {"accept": "通过|Approve", "reject": "驳回更正|Reject correction"},
            ),
            proof(),
        ],
        roles=LEADS,
        when=lambda r: r.state == "draft" or (r.state == "active" and r.review_needed),
        style="primary",
    )
    def review(self, r, d):
        p.check(self, r, d)
