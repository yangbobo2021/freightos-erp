# SPDX-FileCopyrightText: 2026 yangbobo2021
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
from ..boards.forms import Lookup, choice, flag, proof, ref, text, xmlfile
from ..borders.decisions import KINDS
from ..borders.policy import FILINGS
from ..tariff.books import CustomsBoard
from . import inbound, notifications, staging
from .models import CDSNotice, CDSTransmission

SENT = Lookup(
    CDSTransmission,
    ("number", "lrn", "conversation", "filing__number"),
    lambda m: m.number + " · " + m.lrn + " · " + m.conversation,
    lambda q, req, n: q.filter(state="sent").defer("xml").exclude(conversation=""),
)
OTHER = {
    "duplicate": "重复消息|Duplicate",
    "mismatch": "与本票无关|Unrelated",
    "outdated": "已由更新决定覆盖|Superseded",
    "other": "已按正式渠道处理|Handled separately",
}
OUTCOMES = {**KINDS, **OTHER, "advice": "已核实提示及后续办理|Advice acknowledged"}
HEADERS = ["记录|Notice", "通知|Code", "实际时刻|Issued", "状态|State"]


def summary(n):
    return [
        link(n, inbound.INBOX),
        " · ".join(p["symbol"] for p in n.parts[:5]),
        stamp(n.next_at or n.received_at),
        state(n.state, inbound.STATES),
    ]


def details(p):
    errors = [e["code"] + " · " + " → ".join(e["fields"]) for e in p["errors"]]
    changes = [
        " → ".join("/".join(filter(None, (x["section"], x["sequence"], x["tag"]))) for x in group)
        for group in p["amendments"]
    ]
    return " · ".join(errors + changes)


def table_of(n):
    return table(
        "原始通知|Notices in this file",
        [
            "顺序|Order",
            "功能码|Code",
            "含义|Meaning",
            "消息编号|Message",
            "签发时间|Issued",
            "参考号|LRN",
            "受理号|MRN",
            "版本|Version",
            "错误或更正位置|Errors or amendments",
        ],
        [
            [
                k,
                p["symbol"],
                label(notifications.CODES[p["code"]][1]),
                p["message"],
                stamp(p["issued"]),
                p["lrn"],
                p["mrn"],
                p["edition"],
                details(p),
            ]
            for k, p in enumerate(n.parts, 1)
        ],
    )


@register
class Inbox(CustomsBoard):
    model = CDSNotice
    slug = inbound.INBOX
    title = "CDS 回执收件箱|CDS notifications"
    noun = "通知|Notification"
    subtitle = "按会话核对回执，复查错误位置、申报号与处理顺序。|Check responses against their conversation, version and issue order."
    select = ("transmission__filing__entry__shipment", "received_by__user")
    states = inbound.STATES
    search = (
        "number",
        "reference",
        "transmission__number",
        "transmission__lrn",
        "transmission__conversation",
        "transmission__filing__entry__shipment__number",
    )
    filters = {
        "transmission": "transmission_id",
        "filing": "transmission__filing_id",
        "shipment": "transmission__filing__entry__shipment_id",
        "customer": "transmission__filing__entry__shipment__customer_id",
        "consol": "transmission__filing__entry__shipment__consol_id",
    }
    columns = [*HEADERS, "原报文|Submission", "LRN", "进度|Progress"]

    def query(self):
        return super().query().defer("xml", "transmission__xml")

    def row(self, n):
        return [
            *summary(n),
            link(n.transmission, staging.SLUG),
            n.transmission.lrn,
            f"{n.cursor}/{len(n.parts)}",
        ]

    def overview(self, q):
        return page(
            metrics=[(inbound.STATES[k], q.filter(state=k).count()) for k in inbound.UNREAD]
        )

    def downloads(self, n):
        if n.checksum and self.req.member.role in self.write:
            return {
                "raw": ("通知原文|Original message", n.number + (".bin" if n.issues else ".xml"))
            }
        return {}

    def download(self, n, key):
        return inbound.verify(n), "application/octet-stream"

    def display(self, n):
        m = n.transmission
        f = m.filing
        notes = []
        if n.issues:
            notes.append(
                note(
                    [
                        n.issues,
                        "Reconcile the original file with the official source. No decision applied.",
                    ],
                    "warning",
                )
            )
        if n.state == "pending":
            item = n.parts[n.cursor]
            outcome = OUTCOMES[notifications.target(f, item)].split("|")
            notes.append(
                note(
                    [
                        f"下一项 · {item['symbol']} · {outcome[0]}",
                        "Next · " + item["symbol"] + " · " + outcome[-1],
                    ]
                )
            )
        return page(
            group(
                "原文核对|Original message",
                [
                    ("关联申报|Filing", link(f, FILINGS)),
                    ("单票|Shipment", external(f.entry.shipment, "shipments")),
                    ("传输|Transmission", link(m, staging.SLUG)),
                    ("通知编号|Source ID", n.reference),
                    ("来源|Source", n.source),
                    ("会话|Conversation", m.conversation),
                    ("LRN", m.lrn),
                    ("接收时间|Received", stamp(n.received_at)),
                    ("接收人|By", n.received_by.user.username),
                    ("原文 SHA-256|Raw SHA-256", n.checksum),
                ],
            ),
            table_of(n),
            table(
                "办理记录|Actions",
                ["顺序|Position", "办理|Response", "经办|By", "时间|Time", "依据|Evidence"],
                [
                    [
                        x.position,
                        label(OUTCOMES[x.target]),
                        x.actor.user.username,
                        stamp(x.created_at),
                        x.evidence,
                    ]
                    for x in n.actions.select_related("actor__user")
                ],
            ),
            notes=notes,
            extra={
                "state": n.state,
                "parts": n.parts,
                "cursor": n.cursor,
                "issues": n.issues,
                "sha256": n.checksum,
            },
        )

    @command(
        "new",
        "导入渠道原文|Import external XML",
        [
            ref("transmission", "已递交报文|Submission", SENT),
            text("reference", "渠道通知编号|Channel notification ID", 80),
            xmlfile("xml", "RES 回执|RES notification"),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, obj, d):
        n = inbound.begin(self, d["transmission"], "file/" + d["reference"], "file")
        return inbound.store(self, n, d["xml"].encode())

    @command(
        "apply",
        "核实下一项|Check next response",
        [
            flag("initial", "拒收针对初次申报本身|Rejection applies to original declaration"),
            proof("渠道、原文和后续办理依据|Evidence and follow-up"),
        ],
        when=lambda n: n.state == "pending",
        style="primary",
        help="逐项核对。放行类通知还需在申报交接中独立复核。|Check each response. A second review of any release is required on the filing.",
    )
    def apply(self, n, d):
        inbound.process(self, n, d)
        return FILINGS, n.transmission.filing

    @command(
        "resolve",
        "登记专项核实|Specialist disposition",
        [
            choice("resolution", "结论|Disposition", OTHER),
            proof("实际查询、决定及办理结果|External finding and handling"),
        ],
        when=lambda n: n.state in ("pending", "exception"),
        roles=LEADS,
        style="danger",
        help="仅用于已独立核实的异常及重复原文，不会自动办理放行。|For independently confirmed exceptions or duplicates. No release will be applied.",
    )
    def resolve(self, n, d):
        inbound.resolve(self, n, d)
