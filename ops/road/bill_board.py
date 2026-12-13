# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from dataclasses import replace
from decimal import Decimal

from ..access import FINANCE, LEADS
from ..boards.base import (
    command,
    external,
    group,
    label,
    link,
    note,
    option,
    page,
    register,
    stamp,
    state,
    suggestions,
    table,
)
from ..boards.forms import area, choice, code, day, lines, proof, text
from ..boards.freight import money
from ..money import formatted
from . import advice, cartage, common, hauling, plans, quotation, tariff_board
from . import billing as a
from .models import RoadBill

READ = tariff_board.READ
STATES = {
    "draft": "待复核|For review",
    "approved": "待开账|Approved",
    "issued": "已开账|Posted",
    "disputed": "异议中|Disputed",
    "rejected": "退回|Rejected",
    "void": "已撤销|Cancelled",
}
RESOLUTIONS = {"uphold": "维持账单|Uphold invoice", "cancel": "撤销账单|Cancel invoice"}
SCOPE = [
    *quotation.SCOPE,
    lines(
        "extras",
        "另计杂费|Accessorials",
        [
            choice("kind", "类别|Type", a.EXTRAS),
            code("issuer", "出具方代码|Issuer code", 100),
            code("reference", "凭据号|Voucher", 100),
            money("amount", "同币种金额|Amount in contract currency"),
            proof("服务及核准凭证|Service and approval"),
        ],
        lo=0,
        hi=40,
        default=[],
    ),
]
SIGN = [
    *[replace(f, readonly=True) for f in SCOPE],
    text("snapshot", "核对摘要|Review digest", 64, readonly=True),
    area("review_note", "异常复核说明|Exception review", 300),
    proof("结算依据|Evidence"),
]


def extra_table(d):
    return table(
        "另计杂费|Accessorials",
        ["类别|Type", "出具方|Issuer", "凭据号|Voucher", "金额|Amount", "依据|Evidence"],
        [
            [label(a.EXTRAS[x["kind"]]), x["issuer"], x["reference"], x["amount"], x["evidence"]]
            for x in d["extras"]
        ],
    )


def history(d):
    h = d["history"]
    return group(
        "相似运次核对|Comparable settlements",
        [
            ("合同计算|Base tariff", d["base"]),
            ("可比已开账数|Comparable postings", h["size"]),
            ("中位数|Median", h.get("middle", "—")),
            ("绝对中位差|MAD", h.get("mad", "—")),
            (
                "复核范围|Assessment",
                label(
                    ("请核实差额|Check variance" if h["unusual"] else "正常范围|Within band")
                    if "unusual" in h
                    else "少于五单，仅展示笔数|Fewer than five samples"
                ),
            ),
            ("比对结算号|Reference bills", " · ".join(h.get("sources", []))),
        ],
    )


def preview(d):
    card, order, data, digest = a.calculate(d)
    ready = data["actual"] and not data["gaps"] and Decimal(data["amount"]) > 0
    values = dict(
        run=d["run"].pk,
        selection=d["selection"],
        order=order.pk if order else None,
        extras=data["extras"],
        snapshot=digest,
    )
    sections = quotation.results(data)
    return suggestions(
        "new" if ready else "",
        [
            option(
                card.reference + " · " + card.currency + " " + data["amount"],
                "核对交接凭据、异常、计费基础和分摊。|Check proof, exceptions, services and allocation.",
                values,
                [sections[0], history(data), extra_table(data), *sections[1:]],
                "可提交|Ready" if ready else "暂不可入账|On hold",
            )
        ],
        "可比账单限同价表、相似路线近 60 单，偏差提示需写明依据。|Up to 60 comparable invoices on the same tariff. Explain any flagged variance.",
    )


@register
class Settlements(common.RoadBoard):
    model = RoadBill
    slug = hauling.BILLS
    title = "公路结算|Road settlements"
    subtitle = "复核运费、外协和签约司机结算，追踪签收更正、分摊及账款。|Review freight, carrier and driver pay against deliveries and postings."
    noun = "公路结算单|Road settlement"
    read = READ
    write = FINANCE
    states = STATES
    select = ("tariff__party", "run", "author__user", "reviewer__user", "issued_by__user", "order")
    search = (
        "number",
        "invoice",
        "run__number",
        "tariff__party__name",
        "order__number",
        "tariff__reference",
        "vouchers__reference",
    )
    filters = {
        "customer": "tariff__party_id",
        "run": "run_id",
        "order": "order_id",
        "tariff": "tariff_id",
        "shipment": ("order__shipment_id", "postings__order__shipment_id"),
        "selection": "selection",
        "direction": "direction",
    }
    columns = [
        "结算单|Settlement",
        "运次|Trip",
        "对象|Scope",
        "往来方|Account",
        "方向|Side",
        "金额|Amount",
        "发票|Invoice",
        "状态|State",
        "更正|Check",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            r.run.number,
            label(quotation.TARGET[r.selection]),
            r.facts["party"],
            r.direction,
            r.currency + " " + r.facts["amount"],
            r.invoice,
            state(r.state, STATES),
            label("待复核|Recheck", "warning") if r.recheck else "",
        ]

    def display(self, r):
        d = r.facts
        rows = list(
            r.postings.select_related("charge", "order", "order__shipment").order_by("order_id")
        )
        operational = self.req.member.role in common.INSPECT
        head = group(
            "开账信息|Posting",
            [
                ("单号|Number", r.number),
                ("发票或应付号|Invoice", r.invoice),
                ("状态|Status", state(r.state, STATES)),
                ("合同|Tariff", link(r.tariff, hauling.TARIFFS, "reference")),
                ("运次|Trip", link(r.run, plans.RUNS) if operational else r.run.number),
                ("对象|Scope", label(quotation.TARGET[r.selection])),
                ("往来方|Account", external(r.tariff.party, "customers", "name")),
                ("方向|Side", r.direction),
                ("登记人|Posted by", r.issued_by.user.username if r.issued_by else ""),
                ("登记时间|Posted", stamp(r.issued)),
                ("到期|Due", r.due),
                ("凭据|Evidence", r.posting),
            ],
        )
        extras = extra_table(d)
        rated = quotation.results(d)
        notes = []
        if r.recheck:
            notes.append(
                note(
                    "签收依据发生变化，暂停核销，请先复核最新交接记录。|Receipt changed. Payments held until checked.",
                    "warning",
                )
            )
        if r.state == "disputed":
            notes.append(
                note("账单异议待解决，暂停核销。|Open dispute. Payments on hold.", "warning")
            )
        return page(
            head,
            table(
                "关联账款|Postings",
                ["委托|Order", "单票|Job", "费用|Charge", "金额|Amount", "发票|Invoice"],
                [
                    [
                        link(x.order, cartage.ORDERS) if operational else x.order.number,
                        external(x.order.shipment, "shipments") if x.order.shipment_id else "",
                        external(x.charge, "charges"),
                        formatted(x.charge.amount, r.currency),
                        x.charge.invoice,
                    ]
                    for x in rows
                ],
            ),
            rated[0],
            history(d),
            *(advice.releases(r) or ()),
            extras,
            *rated[1:],
            group(
                "结算复核|Decision",
                [
                    ("提交人|Author", r.author.user.username),
                    ("结算依据|Evidence", r.evidence),
                    ("偏差解释|Exception", r.review_note),
                    ("审批人|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                    ("审批|Decision", r.decision),
                    ("撤销|Cancellation", r.reason),
                    ("摘要|Digest", r.snapshot),
                ],
            ),
            table(
                "异议处理|Disputes",
                [
                    "编号|Number",
                    "异议凭证|Reference",
                    "提出人|Author",
                    "依据|Evidence",
                    "决定|Decision",
                    "复核人|Reviewer",
                    "处理凭证|Resolution",
                ],
                [
                    [
                        x.number,
                        x.reference,
                        x.author.user.username,
                        x.evidence,
                        label(RESOLUTIONS.get(x.state, "待处理|Open")),
                        x.reviewer.user.username if x.reviewer_id else "",
                        x.decision,
                    ]
                    for x in r.disputes.select_related("author__user", "reviewer__user").order_by(
                        "pk"
                    )
                ],
            ),
            table(
                "签收复核|Receipt checks",
                ["时间|Time", "复核人|Reviewer", "核实凭据|Receipts", "依据|Evidence"],
                [
                    [
                        stamp(x.created_at),
                        x.reviewer.user.username,
                        " · ".join(p["number"] for p in x.proofs),
                        x.evidence,
                    ]
                    for x in r.checks.select_related("reviewer__user").order_by("-pk")
                ],
            ),
            metrics=[
                ("结算额|Total", r.currency + " " + d["amount"]),
                ("委托|Orders", len(d["shares"])),
                ("回执|Receipts", len(d["proofs"])),
            ],
            extra=dict(
                state=r.state,
                amount=d["amount"],
                currency=r.currency,
                recheck=r.recheck,
                charges=[x.charge_id for x in rows],
            ),
            prints=[
                dict(
                    title=["公路运输对账单", "Haulage statement"],
                    code=r.invoice,
                    sections=advice.statement(r),
                    footer=["以正式账单为准", "Reconcile against the issued invoice"],
                )
            ]
            if r.state == "issued" and not r.recheck
            else [],
            notes=notes,
        )

    def downloads(self, r):
        return {
            "detail": (
                "结算底稿及签收复核|Settlement and receipt checks",
                r.number + "-haulage.json",
            )
        }

    def download(self, r, key):
        return json.dumps(
            dict(
                number=r.number,
                invoice=r.invoice,
                state=r.state,
                snapshot=r.snapshot,
                facts=r.facts,
                recheck=r.recheck,
                checks=[
                    dict(
                        user=x.reviewer.user.username,
                        at=x.created_at.isoformat(),
                        proofs=x.proofs,
                        evidence=x.evidence,
                    )
                    for x in r.checks.select_related("reviewer__user").order_by("pk")
                ],
            ),
            ensure_ascii=False,
            indent=2,
        ).encode(), "application/json"

    @command(
        "calculate",
        "测算公路结算|Prepare settlement",
        SCOPE,
        create=True,
        preview=True,
        style="ai",
        help=quotation.HELP,
    )
    def calculate(self, r, d):
        return preview(d)

    @command("new", "提交公路结算|Submit settlement", SIGN, create=True)
    def new(self, r, d):
        return a.submit(self, d)

    @command(
        "review",
        "复核公路结算|Review settlement",
        tariff_board.REVIEW_FIELDS,
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "issue",
        "登记公路账单|Post invoice",
        [
            code("invoice", "账单或付款号|Invoice reference", 100),
            day("due", "到期日|Due date"),
            proof(),
        ],
        when=lambda r: r.state == "approved",
        style="primary",
    )
    def issue(self, r, d):
        a.issue(self, r, d)

    @command(
        "publish",
        "发布给签约司机|Share with contractor",
        [
            text("username", "核对当班账号|Confirm assigned username", 150),
            proof("发布授权|Release authorisation"),
        ],
        when=lambda r: (
            r.tariff.side == "driver"
            and advice.issuable(r)
            and not r.advices.filter(withdrawn=None).exists()
        ),
        help="在本人账号展示已核准的费用项目和核销进度。请先核对司机与收款方。|Share issued items and payment progress in the driver's account. Verify driver and payee first.",
    )
    def publish(self, r, d):
        advice.publish(self, r, d)

    @command(
        "recall",
        "收回司机访问|Revoke statement access",
        [proof()],
        when=lambda r: r.tariff.side == "driver" and r.advices.filter(withdrawn=None).exists(),
    )
    def recall(self, r, d):
        advice.withdraw(self, r, d)

    @command(
        "cancel",
        "撤回结算|Cancel settlement",
        [proof()],
        when=lambda r: r.state in a.OPEN,
        style="danger",
    )
    def cancel(self, r, d):
        a.cancel(self, r, d)

    @command(
        "dispute",
        "提出账单异议|Raise dispute",
        [code("reference", "异议编号|Reference", 100), proof()],
        when=lambda r: r.state == "issued",
    )
    def dispute(self, r, d):
        a.dispute(self, r, d)

    @command(
        "resolve",
        "处理账单异议|Resolve dispute",
        [choice("decision", "结论|Decision", RESOLUTIONS), proof()],
        roles=LEADS,
        when=lambda r: r.state == "disputed",
        style="primary",
    )
    def resolve(self, r, d):
        a.resolve(self, r, d)

    @command(
        "confirm",
        "确认更正后金额|Verify amended proof",
        [proof()],
        roles=LEADS,
        when=lambda r: r.recheck and r.state in a.POSTED,
        style="primary",
    )
    def confirm(self, r, d):
        a.confirm(self, r, d)
