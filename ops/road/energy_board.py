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
from ..boards.forms import (
    Lookup,
    area,
    choice,
    code,
    count,
    day,
    number,
    proof,
    ref,
    sheetfile,
    text,
)
from ..boards.freight import PARTIES, currency, money
from ..boards.freight import amount_text as num
from ..models import Role
from ..money import formatted, rounded
from . import common as c
from . import energy as e
from . import energy_service as a
from . import intake, tariff_board
from .bill_board import RESOLUTIONS, STATES
from .models import EnergyStatement, Fleet

FLEET = ref(
    "fleet",
    "自营车队|In-house fleet",
    Lookup(Fleet, ("number", "code", "name"), lambda x: x.code + " · " + x.name, {"kind": "own"}),
)
INPUT = [
    FLEET,
    ref("vendor", "供应商|Provider", PARTIES),
    code("invoice", "账单号|Statement reference", 100),
    day("start", "首日|First day"),
    day("end", "末日|Last day"),
    currency(),
    money("amount", "账单总额|Statement total"),
    count("hours", "最大时间差 · 小时|Maximum gap in hours", 1, 72, default=12),
    number(
        "tolerance", "最大量差 · %|Maximum quantity difference · %", 0, 5, places=2, default="0"
    ),
    sheetfile(
        "data",
        "能源交易 · CSV / XLSX|Transactions · CSV / XLSX",
        hint="列名 reference,asset,at,fuel,quantity,amount,meter。时间带 UTC 偏移，读数编号可选，同次合并填相同编号。|Headings reference,asset,at,fuel,quantity,amount,meter. Include a UTC offset. Use the same reading ID to combine transactions.",
    ),
]
SIGN = [
    *[replace(f, readonly=True) for f in INPUT],
    text("snapshot", "摘要|Digest", 64, readonly=True),
    area("deviation", "量差或价格复核|Variance review", 300),
    proof(),
]


def tables(d):
    rows = d["matched"]
    totals = []
    for fuel, h in d["history"].items():
        items = [x for x in rows if x["fuel"] == fuel and not x.get("error")]
        amount = sum(Decimal(x["amount"]) for x in items)
        km = sum(Decimal(x["km"]) for x in items)
        measured = sum(Decimal(x["actual"]) for x in items)
        totals.append(
            [
                label(c.ENERGY[fuel]),
                len(items),
                num(measured),
                num(km),
                formatted(amount, d["currency"]),
                num(rounded(measured * 100 / km, 4)) if km else "—",
                num(rounded(amount / km, 6)) if km else "—",
                h["size"],
                num(rounded(Decimal(h["median"]), 6)) if "median" in h else "—",
            ]
        )
    return [
        table(
            "核对通过部分|Matched intervals",
            [
                "能源|Energy",
                "读数|Readings",
                "实测|Reported",
                "里程 km|Distance km",
                "账单金额|Amount",
                "百公里用量|Units/100 km",
                "每公里成本|Cost/km",
                "样本数|Sample",
                "历史单价中位数|Median price",
            ],
            totals,
        ),
        table(
            "读数匹配|Reading matches",
            [
                "源表行号|Rows",
                "设备|Asset",
                "能源|Energy",
                "实测记录|Reading",
                "记录时间|Observed",
                "交易量|Billed",
                "实测量|Measured",
                "量差|Difference",
                "单价|Unit price",
                "金额|Amount",
                "时间差 s|Gap s",
                "里程 km|Distance km",
                "百公里用量|Units/100 km",
                "每公里成本|Cost/km",
                "候选数|Candidates",
                "候选编号（前十二）|First 12 IDs",
                "核对|Check",
            ],
            [
                [
                    ", ".join(str(n) for n in x["rows"]),
                    x["asset"],
                    label(c.ENERGY[x["fuel"]]),
                    "R" + str(x["reading"]) if x.get("reading") else "",
                    stamp(x.get("observed")),
                    x["quantity"],
                    x.get("actual", ""),
                    x.get("deviation", ""),
                    x.get("unit", ""),
                    formatted(x["amount"], d["currency"]),
                    x.get("seconds", ""),
                    x.get("km", ""),
                    x.get("per_hundred", ""),
                    x.get("cost_km", ""),
                    x["count"],
                    " · ".join(x["candidates"]),
                    x.get("error") or " · ".join(x.get("warnings", [])),
                ]
                for x in rows
            ],
        ),
        table(
            "原始交易|Source transactions",
            [
                "行号|Row",
                "交易号|Transaction",
                "设备|Asset",
                "时间|Time",
                "能源|Energy",
                "数量|Units",
                "金额|Amount",
                "指定编号|Requested reading",
            ],
            [
                [
                    x["row"],
                    x["reference"],
                    x["asset"],
                    stamp(x["at"]),
                    label(c.ENERGY[x["fuel"]]),
                    x["quantity"],
                    formatted(x["amount"], d["currency"]),
                    x["meter"],
                ]
                for x in d["rows"]
            ],
        ),
    ]


def preview(board, d):
    facts, digest = e.calculate(board, d)
    good = not facts["errors"]
    values = dict(**intake.references(d), snapshot=digest)
    return suggestions(
        "new" if good else "",
        [
            option(
                d["invoice"] + " · " + d["currency"] + " " + facts["amount"],
                "按车辆和能源种类匹配。优先最小总量差，再按秒比较总时差。|Match by vehicle and energy type, minimising quantity differences then time differences.",
                values,
                tables(facts),
                "匹配完成|Matched" if good else "需指定读数或补充记录|Resolve readings",
            )
        ],
        "单价异常、缺少区间里程或有量差时请复核。|Explain any price, distance or quantity flags.",
        [
            note(
                "仍有读数未匹配或存在多组同优解，请核对下表。|Resolve incomplete or ambiguous matches.",
                "warning",
            )
        ]
        if not good
        else [],
    )


@register
class EnergyBills(c.RoadBoard):
    model = EnergyStatement
    slug = e.BOARD
    read = (*FINANCE, Role.AUDITOR)
    write = FINANCE
    title = "能源对账|Energy reconciliation"
    noun = "能源账单|Energy bill"
    subtitle = "按车辆和实测用能核对供应商交易及每公里费用。|Reconcile purchases against vehicle readings and compare cost per kilometre."
    columns = [
        "对账单|Number",
        "供应商|Vendor",
        "账单|Invoice",
        "车队|Fleet",
        "账期末|Through",
        "金额|Amount",
        "状态|State",
    ]
    states = STATES
    select = ("vendor", "fleet", "charge", "author__user", "reviewer__user", "issued_by__user")
    filters = {"customer": "vendor_id", "fleet": "fleet_id", "asset": "matches__reading__asset_id"}
    search = (
        "number",
        "invoice",
        "vendor__name",
        "fleet__code",
        "matches__tickets__reference",
        "matches__reading__asset__code",
    )

    def row(self, r):
        return [
            link(r, self.slug),
            r.facts["vendor"],
            r.invoice,
            r.fleet.code,
            r.end,
            r.currency + " " + r.facts["amount"],
            state(r.state, self.states),
        ]

    def display(self, r):
        d = r.facts
        head = group(
            "对账依据|Match scope",
            [
                ("供应商|Vendor", external(r.vendor, "customers", "name")),
                ("账单|Invoice", r.invoice),
                ("车队|Fleet", d["fleet"]),
                ("时区|Time zone", d["zone"]),
                ("账期|Period", str(r.start) + " → " + str(r.end)),
                ("时差上限 h|Time limit h", d["hours"]),
                ("量差上限 %|Tolerance %", d["tolerance"]),
                ("文件摘要|File digest", d["checksum"]),
                ("核对摘要|Match digest", r.snapshot),
                ("量差或价格复核|Variance review", r.deviation),
            ],
        )
        detail = tables(d)
        return page(
            head,
            *detail,
            group(
                "核准及应付|Approval and payable",
                [
                    ("提交人|Prepared by", r.author.user.username),
                    ("依据|Evidence", r.evidence),
                    ("复核人|Reviewer", r.reviewer.user.username if r.reviewer_id else ""),
                    ("复核意见|Review", r.decision),
                    ("入账人|Posted by", r.issued_by.user.username if r.issued_by_id else ""),
                    ("应付|Payable", external(r.charge, "charges") if r.charge_id else ""),
                    ("开账依据|Posting", r.posting),
                    ("撤销|Cancellation", r.reason),
                ],
            ),
            table(
                "异议记录|Disputes",
                ["凭证|Reference", "依据|Evidence", "结果|Outcome", "复核|Review"],
                [
                    [
                        x.reference,
                        x.evidence,
                        label(RESOLUTIONS.get(x.state, "待处理|Open")),
                        x.decision,
                    ]
                    for x in r.claims.order_by("-pk")
                ],
            ),
            metrics=[
                ("账单总额|Total", r.currency + " " + d["amount"]),
                ("交易笔数|Purchases", len(d["rows"])),
                ("读数|Readings", len(d["matched"])),
            ],
            extra=dict(
                state=r.state, charge=r.charge_id, amount=d["amount"], warnings=d["needs_review"]
            ),
            prints=[
                dict(
                    title=["车队能源对账表", "Fleet energy reconciliation"],
                    code=r.number,
                    sections=[head, detail[0], detail[2]],
                    footer=["内部复核", "Internal review"],
                )
            ],
        )

    def downloads(self, r):
        return {"detail": ("对账明细|Reconciliation details", r.number + ".json")}

    def download(self, r, key):
        return json.dumps(
            dict(number=r.number, snapshot=r.snapshot, facts=r.facts), ensure_ascii=False, indent=2
        ).encode(), "application/json"

    @command(
        "match",
        "匹配能源交易|Match purchases",
        INPUT,
        create=True,
        preview=True,
        style="ai",
        help="同一账单限一种币种，最多 500 行。以车队时区确定账期。请勿导入卡号及个人信息。|Up to 500 rows per currency and invoice in fleet local time. Exclude card numbers and personal details.",
    )
    def match(self, r, d):
        return preview(self, d)

    @command("new", "提交能源对账|Submit reconciliation", SIGN, create=True)
    def new(self, r, d):
        return a.submit(self, d)

    @command(
        "review",
        "复核能源账单|Review statement",
        tariff_board.REVIEW_FIELDS,
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "issue",
        "登记能源应付|Post energy payable",
        [day("due", "到期日|Due"), proof()],
        when=lambda r: r.state == "approved",
        style="primary",
    )
    def issue(self, r, d):
        a.post(self, r, d)

    @command(
        "cancel",
        "撤回能源账单|Withdraw statement",
        [proof()],
        when=lambda r: r.state in ("draft", "approved"),
        style="danger",
    )
    def cancel(self, r, d):
        a.cancel(self, r, d)

    @command(
        "dispute",
        "提出能源异议|Raise dispute",
        [code("reference", "异议号|Reference", 100), proof()],
        when=lambda r: r.state == "issued",
    )
    def dispute(self, r, d):
        a.dispute(self, r, d)

    @command(
        "resolve",
        "处理能源异议|Resolve dispute",
        [choice("decision", "结论|Decision", RESOLUTIONS), proof()],
        roles=LEADS,
        when=lambda r: r.state == "disputed",
    )
    def resolve(self, r, d):
        a.resolve(self, r, d)
