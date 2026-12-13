# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS
from ..boards.base import command, group, label, link, page, register, stamp, state, table
from ..boards.forms import choice, code, proof, text
from ..controls.registers import Reviewable
from ..models import Role
from . import common as c
from . import variances as a
from .models import RiverVariance

OPS = (*c.OPS, Role.SERVICE, Role.WAREHOUSE)
DETAILS = [
    text("damage", "破损或异常说明|Damage or condition", 300, False),
    text("custody", "保管方和现场位置|Custodian and location", 200),
]


def measurement(m):
    return (
        str(m["packages"]) + " / " + m["weight"] + " kg" + (" · " + m["seal"] if m["seal"] else "")
    )


def listing(**kw):
    items = (
        RiverVariance.objects.filter(**kw)
        .select_related("load__lot", "load__hop__last__terminal")
        .order_by("-pk")
    )
    if not items.exists():
        return None
    return table(
        "货差与处置|Discrepancies",
        [
            "报告|Reference",
            "货批|Lot",
            "码头|Terminal",
            "前程件重封志|Before",
            "实测件重封志|Actual",
            "案号|Claim",
            "状态|Status",
        ],
        [
            [
                link(x, a.BOARD),
                x.load.lot.mark,
                c.terminal(x.load.hop.last.terminal),
                measurement(x.expected),
                measurement(a.snapshot(a.quantities(x))),
                x.claim,
                state(x.state, a.STATES),
            ]
            for x in items
        ],
    )


@register
class Claims(c.RiverBoard):
    slug = a.BOARD
    title = "驳运货差与索赔|Barge discrepancies"
    subtitle = "按实测交接，跟进货权人指示与索赔处理。|Reconcile discharge measurements and follow the claim through resolution."
    noun = "货差|Discrepancy"
    model = RiverVariance
    write = OPS
    states = a.STATES
    select = (
        *c.VERIFIERS,
        "load__hop__run",
        "load__hop__last__terminal",
        "load__lot__order",
        "load__vessel",
        "closed_by__user",
        "movement",
    )
    search = (
        "number",
        "reference",
        "claim",
        "load__lot__code",
        "load__lot__mark",
        "load__lot__order__number",
        "authority",
        "closing",
    )
    filters = {
        "customer": ("load__lot__order__customer_id", "load__lot__order__operator_id"),
        "shipment": "load__lot__order__shipment_id",
        "container": "load__lot__box_id",
        "run": "load__hop__run_id",
        "order": "load__lot__order_id",
    }
    columns = [
        "编号|Number",
        "委托|Order",
        "交接码头|Terminal",
        "货批|Lot",
        "原交接|Expected",
        "实测|Observed",
        "案号|Claim",
        "状态|State",
    ]

    def row(self, r):
        lot = r.load.lot
        return [
            link(r, self.slug),
            c.order(lot.order),
            c.terminal(r.load.hop.last.terminal),
            lot.mark,
            measurement(r.expected),
            measurement(a.snapshot(a.quantities(r))),
            r.claim,
            state(r.state, a.STATES),
        ]

    def display(self, r):
        lot = r.load.lot
        hop = r.load.hop
        after = a.snapshot(a.quantities(r))
        return page(
            group(
                "卸船核对|Discharge reconciliation",
                [
                    ("报告时间|Reported", stamp(r.at)),
                    ("凭证|Reference", r.reference),
                    ("委托|Order", c.order(lot.order)),
                    ("航次|Voyage", c.voyage(hop.run)),
                    ("卸货码头|Terminal", c.terminal(hop.last.terminal)),
                    ("访问号|Visit", hop.last.visit),
                    ("船号|Vessel", c.craft(r.load.vessel)),
                    ("箱号|Container", lot.code),
                    ("货批|Lot", lot.mark),
                    ("交接方|Counterparty", r.counterparty),
                    ("货损说明|Damage", r.damage),
                    ("保管|Custody", r.custody),
                ],
            ),
            table(
                "件重与封志|Measurements",
                ["记录|Source", "件数|Packages", "含箱 kg|Gross kg", "封志|Seal"],
                [
                    [label("原委托|Contract"), lot.packages, str(lot.gross), lot.seal],
                    [
                        label("上次交接|Previous handover"),
                        *map(r.expected.get, ("packages", "weight", "seal")),
                    ],
                    [label("本次实测|Observed"), *map(after.get, ("packages", "weight", "seal"))],
                ],
            ),
            Reviewable.audit(self, r),
            group(
                "处置与结案|Disposition and outcome",
                [
                    ("复核时间|Reviewed", stamp(r.agreed)),
                    ("处置及放行授权|Authority", r.authority),
                    ("案件或备案|Claim or file", r.claim),
                    ("卸船回执|Discharge", r.movement.number if r.movement_id else ""),
                    ("结案方式|Outcome", label(a.OUTCOMES[r.outcome]) if r.outcome else ""),
                    ("结案时间|Closed", stamp(r.resolved)),
                    ("结案凭证|Reference", r.closing),
                    ("处理依据|Resolution", r.resolution),
                    ("结案人|Closed by", r.closed_by.user.username if r.closed_by_id else ""),
                ],
            ),
            extra=dict(
                state=r.state, expected=r.expected, actual=after, claim=r.claim, outcome=r.outcome
            ),
        )

    @command(
        "review",
        "复核处置|Review discrepancy",
        [
            *c.REVIEW_INPUT,
            c.AT,
            code("claim", "索赔或备案编号|Claim or file reference", 100, False),
            text(
                "authority",
                "委托方、承运方及适用机构授权|Parties and any agency clearance",
                200,
                False,
            ),
        ],
        when=c.pending,
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "settle",
        "登记结案|Record resolution",
        [
            choice("outcome", "结案结果|Outcome", a.OUTCOMES),
            c.AT,
            c.REF,
            proof("责任方回执与结案依据|Response and supporting evidence"),
        ],
        when=lambda r: r.state == "applied",
        roles=(*LEADS, Role.SERVICE),
        style="primary",
    )
    def settle(self, r, d):
        a.settle(self, r, d)
