# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS
from ..boards.base import (
    command,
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
from ..boards.forms import choice, code, count, lines, proof, text, xmlfile
from ..controls.registers import Reviewable
from ..models import Role
from . import common as c
from . import eri_facts as f
from . import eri_flow as a
from .change_board import Rescheduling
from .models import RiverReport

TEAM = (*c.OPS, Role.CUSTOMS)
READ = (*TEAM, Role.AUDITOR)
HEADER = [
    choice("message", "报文|Message", f.MESSAGES, default=f.VOY),
    choice("usage", "环境|Environment", f.USAGES, default="test"),
    choice("function", "用途|Function", {i: f.FUNCTIONS[i] for i in ("9", "5")}, default="9"),
    count(
        "section",
        "起站序号|First call",
        1,
        23,
        default=1,
        hint="航次计划填 1，货物通报按相邻港口分段。|Enter 1 for voyage plans. For goods choose the first of two adjacent calls.",
    ),
    text("sender", "发件人标识|Sender ID", 25),
    text("receiver", "接收方标识|Receiver ID", 25),
]
DIMS = [
    count("length", "总长 cm|Length cm", 1, 99999, required=False),
    count("width", "宽 cm|Width cm", 1, 9999, required=False),
    count("draught", "吃水 cm|Draught cm", 1, 9999, required=False),
    count("tonnage", "核定最大载量 t|Maximum capacity t", 0, 999999, required=False),
]
DETAILS = [
    text("name", "发件单位|Sender name", 35),
    text("scenario", "双方约定的测试场景号|Agreed test scenario", 35, False),
    code("means", "船组类型代码|Transport means", 4),
    *DIMS,
    lines(
        "vessels",
        "船组明细|Vessel particulars",
        [
            code("serial", "船舶 ENI|Vessel ENI", 8),
            code("kind", "船舶类型代码|Vessel type", 4),
            *DIMS,
        ],
        hi=19,
    ),
    lines(
        "boxes",
        "集装箱明细|Containers",
        [
            code("box", "箱号|Container", 11),
            code("iso", "ISO 箱型|ISO size/type", 4),
            code("slot", "船内箱位 BBBRRTT|Position BBBRRTT", 7),
        ],
        lo=0,
        hi=99,
        default=[],
    ),
    text("snapshot", "数据版本|Snapshot", 64, readonly=True),
    proof(),
]
CANCEL = [
    choice("reason_code", "取消原因|Cancellation reason", f.REASONS, required=False),
    text("reason_text", "取消说明|Explanation", 70, False),
    proof(),
]
OUTCOME = {"AP": "接收确认|Acknowledged", "RE": "退回|Rejected"}


def manifest(facts):
    return [
        table(
            "航次范围|Scheduled calls",
            [
                "站序|Call",
                "码头|Terminal",
                "地点|Location",
                "RIS",
                "访问号|Visit",
                "预计靠泊|ETA",
                "预计离泊|ETD",
            ],
            [
                [
                    x["seq"],
                    x["code"],
                    x["locode"],
                    x["ris"],
                    x["visit"],
                    stamp(x["start"]),
                    stamp(x["end"]),
                ]
                for x in facts["calls"]
            ],
        ),
        table(
            "船组成员|Formation",
            ["ENI", "船名|Name", "船旗|Flag", "推进|Propulsion"],
            [
                [x["serial"], x["name"], x["flag"], "BRY" if x["propulsion"] else "BRN"]
                for x in facts["fleet"]
            ],
        ),
        table(
            "本段配载|Section cargo",
            [
                "项|Line",
                "委托|Order",
                "货批|Lot",
                "品名|Goods",
                "装港|Load",
                "卸港|Discharge",
                "船号|ENI",
                "箱号|Container",
                "件数|Pieces",
                "含箱 kg|Gross kg",
                "货物 kg|Cargo kg",
            ],
            [
                [
                    x["seq"],
                    x["order"],
                    x["mark"],
                    x["cargo"],
                    x["pickup"]["locode"],
                    x["drop"]["locode"],
                    x["vessel"],
                    x["box"],
                    x["pieces"],
                    x["kg"],
                    x["contents"],
                ]
                for x in facts["lots"]
            ],
        )
        if facts["lots"]
        else None,
    ]


def log(board, r):
    if board.req.member.role not in READ or not r.reports.exists():
        return None
    return table(
        "电子报告|Electronic reporting",
        [
            "报文号|Reference",
            "环境|Usage",
            "类别|Message",
            "版本|Revision",
            "起站|Section",
            "接收方|Receiver",
            "状态|State",
        ],
        [
            [
                link(x, a.BOARD),
                label(f.USAGES[x.usage]),
                x.message.upper(),
                x.sequence,
                x.section,
                x.receiver,
                state(x.state, a.STATES),
            ]
            for x in r.reports.order_by("-pk")[:100]
        ],
    )


def open_run(r):
    return r.state in ("booked", "moving")


class Reporting(Rescheduling):
    @command(
        "eri",
        "准备 ERI 申报|Prepare ERI report",
        HEADER,
        roles=TEAM,
        when=open_run,
        preview=True,
        style="ai",
        help="从确认的航次、船组及配载准备报文。当前货物模板覆盖非危险、非液体货。|Prepare from booked calls, vessels and allocations. Goods profile covers non-dangerous, non-liquid cargo.",
    )
    def eri(self, r, d):
        vals, facts, prior = a.suggestion(self, r, d)
        src = prior.number if prior else ""
        return suggestions(
            "compose_eri",
            [
                option(
                    [d["message"].upper() + " · " + r.voyage] * 2,
                    ["核对沿用资料 · " + src, "Check reused details · " + src]
                    if src
                    else "首次准备，请核实所有船舶资料。|First report. Verify vessel particulars.",
                    vals,
                    [x for x in manifest(facts) if x],
                )
            ],
            "航次计划不填尺寸。货物通报需核对船组及各船尺寸、吃水和载量。吃水与箱位不沿用。|Omit dimensions for voyage plans. Supply dimensions, draught and capacity for goods reports. Draught and stowage are never carried over.",
        )

    @command(
        "compose_eri",
        "生成 ERI 核对稿|Build ERI draft",
        [*HEADER, *DETAILS],
        roles=TEAM,
        when=open_run,
        help="ERIVOY 不填尺寸。ERINOT 要求完整船组和逐船数据。|Leave dimensions blank for ERIVOY. For ERINOT supply both convoy and individual details.",
    )
    def compose_eri(self, r, d):
        return a.create(self, r, dict(d, reason_code="", reason_text=""))


@register
class Reports(c.RiverBoard):
    slug = a.BOARD
    model = RiverReport
    title = "内河电子申报 ERI|Inland reporting · ERI"
    subtitle = "从驳船航次生成 ERIVOY 和 ERINOT。核对版本、交付及响应。|Prepare from a barge rotation. Reconcile editions, delivery and receipts."
    noun = "报文|Report"
    select = (*c.VERIFIERS, "run", "sent_by__user", "received_by__user", "previous")
    read = READ
    write = TEAM
    search = (
        "number",
        "message",
        "common",
        "run__number",
        "run__voyage",
        "sender",
        "receiver",
        "reference",
        "receipt",
        "checksum",
    )
    filters = {"run": "run_id", "customer": "run__formation__operator_id"}
    columns = [
        "报文号|Number",
        "环境|Usage",
        "航次|Voyage",
        "报文|Message",
        "起站|Call",
        "用途|Function",
        "接收方|Receiver",
        "版本|Revision",
        "状态|Status",
    ]
    states = a.STATES

    def row(self, r):
        return [
            link(r, self.slug),
            label(f.USAGES[r.usage]),
            c.voyage(r.run),
            r.message.upper(),
            r.section,
            label(f.FUNCTIONS[r.function]),
            r.receiver,
            r.sequence,
            state(r.state, a.STATES),
        ]

    def display(self, r):
        d = r.params
        trail = r.run.reports.filter(**f.channel(d)).order_by("-sequence")
        return page(
            group(
                "申报链|Reporting thread",
                [
                    ("航次|Voyage", c.voyage(r.run)),
                    ("报文|Message", r.message.upper() + " 1.4"),
                    ("用途|Function", label(f.FUNCTIONS[r.function])),
                    ("环境|Environment", label(f.USAGES[r.usage])),
                    ("测试场景|Test scenario", d["scenario"]),
                    ("发件方|Sender", r.sender + " · " + d["name"]),
                    ("接收方|Receiver", r.receiver),
                    ("生成时间|Generated", stamp(r.generated)),
                    ("起站|First call", r.section),
                    ("运输工具类型|Transport type", d["means"]),
                    ("共同标识|Common reference", r.common),
                    ("版本|Revision", r.sequence),
                    ("前件|Supersedes", link(r.previous, self.slug) if r.previous_id else ""),
                    (
                        "撤销原因|Cancellation",
                        d["reason_code"] + " " + d["reason_text"] if d["reason_code"] else "",
                    ),
                    ("SHA-256", r.checksum),
                ],
            ),
            *manifest(r.facts),
            table(
                "申报船舶资料|Declared particulars",
                [
                    "ENI",
                    "类型|Type",
                    "长 cm|Length cm",
                    "宽 cm|Width cm",
                    "吃水 cm|Draught cm",
                    "载量 t|Capacity t",
                ],
                [
                    [
                        x.get("serial", "—"),
                        x.get("kind", d["means"]),
                        *[x[k] if x[k] is not None else "" for k in f.DIMS],
                    ]
                    for x in [d, *d["vessels"]]
                ],
            ),
            table(
                "箱型与箱位|Container positions",
                ["箱号|Container", "ISO", "BBBRRTT"],
                [[x["box"], x["iso"], x["slot"]] for x in d["boxes"]],
            )
            if d["boxes"]
            else None,
            Reviewable.audit(self, r),
            group(
                "外部交接记录|External handoff",
                [
                    ("核对时间|Reviewed", stamp(r.reviewed)),
                    ("交付时间|Handed over", stamp(r.sent)),
                    ("通道凭证|Delivery reference", r.reference),
                    ("交付依据|Evidence", r.dispatch),
                    ("经办人|Recorded by", r.sent_by.user.username if r.sent_by_id else ""),
                    ("收到时间|Received", stamp(r.received)),
                    ("回执编号|Receipt", r.receipt),
                    ("响应方|Party", r.details.get("party", "")),
                    ("响应结果|Response", label(OUTCOME[r.outcome]) if r.outcome else ""),
                    (
                        "核对人|Reconciled by",
                        r.received_by.user.username if r.received_by_id else "",
                    ),
                    ("原因代码|Error", r.details.get("error", "")),
                    ("退件说明|Reason", " / ".join(r.details.get("notes", []))),
                    ("回执依据|Evidence", r.resolution),
                    ("回执 SHA-256|Receipt SHA-256", r.digest),
                ],
            ),
            table(
                "历次报文|History",
                ["报文号|Message", "版本|Revision", "用途|Function", "状态|State", "回执|Response"],
                [
                    [
                        link(x, self.slug),
                        x.sequence,
                        label(f.FUNCTIONS[x.function]),
                        state(x.state, a.STATES),
                        x.receipt,
                    ]
                    for x in trail
                ],
            ),
            notes=[
                note(
                    "ERIVOY 的回件记录接收方确认，不表示主管机关批准。|ERIVOY receipts record delivery acknowledgement only."
                )
                if r.message == f.VOY
                else note(
                    "请通过已授权的外部渠道办理正式报送。|Use an authorised external channel for filing."
                )
            ],
            extra=dict(
                state=r.state,
                usage=r.usage,
                sequence=r.sequence,
                checksum=r.checksum,
                outcome=r.outcome,
                previous=r.previous_id,
                reference=r.receipt,
            ),
        )

    @command(
        "review",
        "复核 ERI 报文|Review ERI file",
        c.REVIEW_INPUT,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "withdraw",
        "撤回未交付稿|Withdraw unsent file",
        [proof()],
        when=lambda r: r.state in ("draft", "approved"),
    )
    def withdraw(self, r, d):
        a.withdraw(self, r, d)

    @command(
        "handoff",
        "登记外部交付|Record external handoff",
        [*c.RECEIPT, text("checksum", "已交付文件 SHA-256|Sent file SHA-256", 64)],
        when=lambda r: r.state == "approved",
        style="primary",
        help="只登记已经发生的交付，不向外发送文件。|Record a completed handoff. This does not transmit a file.",
    )
    def handoff(self, r, d):
        a.sent(self, r, d)

    @command(
        "response",
        "核对 ERIRSP 回执|Reconcile ERIRSP",
        [xmlfile("response", "ERIRSP 原文|Original ERIRSP"), c.AT, proof()],
        when=lambda r: r.state == "sent" and r.message == f.NOT,
        style="primary",
    )
    def response(self, r, d):
        a.receive(self, r, d)

    @command(
        "ack",
        "登记航次计划回件|Record plan acknowledgement",
        [
            choice("outcome", "接收结果|Response", OUTCOME),
            choice("usage", "环境|Environment", f.USAGES),
            code("correlates", "所回报文号|Original message", 35),
            text("receiver", "接收方标识|Receiver ID", 25),
            text("party", "回件方|Reply party", 140),
            *c.RECEIPT,
        ],
        when=lambda r: r.state == "sent" and r.message == f.VOY,
        style="primary",
    )
    def ack(self, r, d):
        a.receive(self, r, d)

    @command(
        "cancel",
        "准备取消报文|Prepare cancellation",
        CANCEL,
        when=lambda r: r.state == "accepted",
        help="货物通报撤销须附原因与说明。航次计划只填写依据。|Give reason and description for ERINOT. For ERIVOY supply evidence only.",
    )
    def cancel(self, r, d):
        return a.cancel(self, r, d)

    def downloads(self, r):
        if self.req.member.role not in (*LEADS, Role.AUDITOR) and r.state in (
            "draft",
            "declined",
            "withdrawn",
        ):
            return {}
        xml = (
            "核对稿 XML|Review copy XML"
            if r.state in ("draft", "declined", "withdrawn")
            else "报文原文 XML|Report XML"
        )
        files = {"file": (xml, f"{r.number}-{r.usage}-{r.message}.xml")}
        if r.response:
            files["response"] = ("回执 XML|Receipt XML", f"{r.number}-{r.usage}-erirsp.xml")
        return files

    def download(self, r, key):
        a.verify(r)
        return (r.response if key == "response" else r.original).encode(), "application/xml"
