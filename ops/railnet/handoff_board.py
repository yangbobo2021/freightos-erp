# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Rail document exchange and reconciliation views."""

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
from ..boards.forms import (
    Lookup,
    choice,
    code,
    count,
    day,
    instant,
    lines,
    proof,
    ref,
    sheetfile,
    text,
    xmlfile,
)
from ..boards.freight import PARTIES, ensure
from ..cds.schemas import parse
from ..files import TYPES
from ..models import Document, Role
from ..rail import common as c
from ..rail import papers
from . import eurasia, reconciliation
from . import handoff as a
from .models import RailHandover, RailOriginal

SCOPE = "交接文件供约定双方核对。须在承运平台另行完成授权、签名和传输。|Exchange data for agreed reconciliation. Complete authorisation, signature and transmission with the carrier."
READ = (*c.OFFICE, Role.CUSTOMS, Role.AUDITOR)
REVIEW = ("author__user", "reviewer__user")
COMMON = [
    ref("partner", "签约接收方|Agreed recipient", PARTIES),
    text("agreement", "双方文件交接约定及版本|Exchange agreement and version", 200),
    text("mandate", "经办人授权及签署依据|Agent and signing authority", 220),
]
SOURCE = Lookup(
    Document,
    ("number", "filename"),
    lambda x: x.number + " · " + x.filename,
    lambda q, req, r: (
        q.filter(
            shipment_id=r.note.plan.order.shipment_id, reviewed_by__isnull=False, archived_reason=""
        ).defer("data", "text")
        if r
        else q.none()
    ),
)
RECEIPT = [
    code("reference", "承运方回件编号|Reply ID", 100),
    instant("received", "收到签认材料时间|Received at"),
    text("counterparty", "实际签认方|Signatory", 140),
    text("signature", "签署或电子认证依据|Signature or authentication evidence", 240),
    text("custody", "原件保管处及平台凭据|Original custody and platform reference", 300),
    proof("原件来源及交接记录|Source and transfer"),
]
EFFECT = {
    "different": "不符|Different",
    "missing": "缺少|Missing",
    "extra": "额外|Additional",
    "verify": "待补核|Verify",
}


def pending(n):
    return n.handovers.filter(state__in=a.PENDING).exists()


def can_present(n):
    return a.available(n) and not pending(n)


def register_view(n):
    return table(
        "电子交接|Electronic handovers",
        ["编号|ID", "渠道|Route", "接收方|Partner", "交出回执|Receipt", "状态|State"],
        [
            [
                link(h, a.SEND),
                label(a.CHANNELS[h.channel]),
                h.partner.name,
                h.reference,
                state(h.state, a.STATES),
            ]
            for h in n.handovers.select_related("partner").defer("file", "coverage").order_by("-pk")
        ],
    )


class HandoverActions(c.RailBoard):
    @command(
        "domestic",
        "准备境内电子交接|Prepare domestic exchange",
        [
            choice(
                "channel",
                "外部办理渠道|External channel",
                {k: a.CHANNELS[k] for k in ("95306", "partner")},
            ),
            *COMMON,
            proof(),
        ],
        when=lambda n: n.profile == "cn" and can_present(n),
        help=SCOPE,
    )
    def domestic(self, n, d):
        return a.present(self, n, d)

    def international_fields(self, n):
        rows = [{"seq": r["seq"]} for r in n.facts["services"]]
        return [
            choice(
                "channel",
                "外部办理渠道|External channel",
                {k: a.CHANNELS[k] for k in ("border", "partner")},
            ),
            *COMMON,
            code("issuer_code", "合同承运人代码|Contract carrier code", 24),
            *([day("contracted", "运输合同日|Contract date")] if n.profile == "cim" else []),
            lines(
                "services",
                "按运单分段核对|Check against each section",
                [
                    count("seq", "原配载段序|Original allocation leg", 1, 6),
                    code("code", "运营企业代码|Carrier code", 24),
                    text("abbreviation", "承运方简称|Abbreviation", 60),
                    code("payer", "付费方代码|Payer code", 40),
                ],
                lo=len(rows),
                hi=len(rows),
                default=rows,
            ),
            proof("参与方、运单字段及适用线路核实|Participants, field mapping and route approval"),
        ]

    @command(
        "international",
        "准备国际联运交接|Prepare international exchange",
        "international_fields",
        when=lambda n: n.profile in eurasia.ROOTS and can_present(n),
        help=SCOPE,
    )
    def international(self, n, d):
        return a.present(self, n, d)


def replies(h):
    return table(
        "历次回件|Returns",
        [
            "编号|ID",
            "承运方回件号|Reply",
            "接收|Received",
            "签认方|Signatory",
            "差异项|Differences",
            "状态|State",
        ],
        [
            [
                link(r, a.COPY),
                r.reference,
                stamp(r.received),
                r.counterparty,
                len(r.findings["issues"]),
                state(r.state, a.INCOMING),
            ]
            for r in h.originals.defer("file").order_by("-pk")
        ],
    )


def available(h):
    return h.state in a.ACTIVE and not h.originals.filter(state="draft").exists()


def trace(title, d):
    if not d:
        return None
    return group(
        title,
        [
            ("时间|At", stamp(d["at"])),
            ("编号|Ref", d["reference"]),
            ("经办|Operator", d["actor"]),
            ("交接方|Party", d["counterparty"]),
            ("依据|Evidence", d["evidence"]),
        ],
    )


def file_bytes(r):
    blob = bytes(r.file)
    ensure(a.checksum(blob) == r.checksum, "请核对文件摘要。")
    return blob


def mime(r):
    return "application/xml" if r.format == "xml" else TYPES["." + r.format]


@register
class Handovers(c.RailBoard):
    model = RailHandover
    slug = a.SEND
    states = a.STATES
    read = READ
    title = "铁路电子交接|Rail document exchange"
    subtitle = "从运单准备境内交接表和联运 XML。核对伙伴、版本、回件与差异。|Prepare domestic worksheets and interline XML. Reconcile partner returns."
    noun = "交接记录|Handover"
    columns = [
        "交接|Handover",
        "运单|Note",
        "版次|Rev",
        "接收方|Partner",
        "约定|Profile",
        "准备时间|Prepared",
        "状态|State",
    ]
    select = ("note__predecessor", "partner", *REVIEW)
    filters = {
        "customer": ("partner_id", "note__plan__order__shipment__customer_id"),
        "shipment": "note__plan__order__shipment_id",
        "note": "note_id",
    }
    search = (
        "number",
        "reference",
        "note__number",
        "note__reference",
        "note__predecessor__reference",
        "partner__name",
        "agreement",
    )

    def query(self):
        return super().query().defer("file", "coverage")

    def row(self, h):
        return [
            link(h, self.slug),
            link(h.note, c.NOTES, "reference"),
            h.note.edition,
            h.partner.name,
            label(papers.PROFILES[h.note.profile]),
            stamp(h.issued),
            state(h.state, self.states),
        ]

    def display(self, h):
        n = h.note
        return page(
            group(
                "交接范围|Exchange scope",
                [
                    ("运单|Note", link(n, c.NOTES)),
                    ("原单号|Bill", n.reference),
                    ("版次|Edition", n.edition),
                    ("适用约定|Terms", label(papers.PROFILES[n.profile])),
                    (
                        "重办前单|Prior note",
                        link(n.predecessor, c.NOTES, "reference") if n.predecessor_id else "",
                    ),
                    ("转换站|Transition", n.facts["boundary"]["name"] if n.boundary_id else ""),
                    ("接收方|Recipient", external(h.partner, "customers", "name")),
                    ("外部办理渠道|Channel", label(a.CHANNELS[h.channel])),
                    ("交换约定|Agreement", h.agreement),
                    ("签署权限|Authority", h.mandate),
                    ("制单|Created", stamp(h.issued)),
                    ("格式|File", h.format.upper()),
                    ("SHA-256", h.checksum),
                ],
            ),
            trace("交出|Dispatched", h.dispatch),
            trace("退回或撤销|Returned or cancelled", h.cancellation),
            replies(h),
            c.decisions(h),
            table(
                "逐字段核实|Field reconciliation",
                ["路径|Key", "项目|Field", "内容|Value"],
                h.coverage,
            ),
            notes=[note(SCOPE)],
            extra=dict(state=h.state, checksum=h.checksum, format=h.format),
        )

    def downloads(self, h):
        if h.state in ("draft", "rejected", "void"):
            return {}
        options = {"data": ("交接文件|Exchange copy", h.number + "." + h.format)}
        if h.format == "xml":
            options["template"] = ("回件结构样本|Return template", h.number + "-example.xml")
        return options

    def download(self, h, key):
        if h.state == "ready":
            a.current(h)
        data = file_bytes(h)
        if key == "template":
            return eurasia.receipt(parse(data), h.checksum, ""), "application/xml"
        return data, mime(h)

    @command(
        "review",
        "复核电子交接|Verify exchange",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
        help=SCOPE,
    )
    def review(self, h, d):
        a.verify(self, h, d)

    @command(
        "send",
        "登记外部交接|Record external handover",
        c.TRACE,
        when=lambda h: h.state == "ready",
        style="primary",
        help=SCOPE,
    )
    def send(self, h, d):
        a.send(self, h, d)

    @command(
        "sheet",
        "核对境内回件表|Check returned worksheet",
        [sheetfile("input", "境内回件|Carrier return"), *RECEIPT],
        when=lambda h: h.format == "xlsx" and available(h),
        style="primary",
    )
    def worksheet(self, h, d):
        return a.receive(self, h, d, "sheet")

    @command(
        "xml",
        "核对联运 XML|Check returned XML",
        [xmlfile("input", "联运回件|Carrier return"), *RECEIPT],
        when=lambda h: h.format == "xml" and available(h),
        style="primary",
        help="回件外层包含本次交接的摘要和承运方回件编号。|The return wrapper identifies this file by checksum and external reference.",
    )
    def xml(self, h, d):
        return a.receive(self, h, d, "xml")

    @command(
        "original",
        "从已核单证定位回件|Locate evidence in document",
        [ref("document", "本票已核单证|Reviewed shipment document", SOURCE), *RECEIPT],
        when=available,
        style="ai",
        help="登记原件后定位文本证据和冲突。需另行复核原件、签章和遗漏。|Find text evidence and conflicts. Independently check signatures and omissions.",
    )
    def original(self, h, d):
        return a.receive(self, h, d, "document")

    @command(
        "cancel",
        "按凭据撤销交接|Record cancellation",
        c.TRACE,
        roles=LEADS,
        when=lambda h: h.state in a.PENDING,
        style="danger",
    )
    def cancel(self, h, d):
        a.cancel(self, h, d)


def report(r):
    result = r.findings
    return [
        table(
            "差异与待核项目|Differences and checks",
            ["项目|Field", "路径|Path", "结果|Finding", "交出|Expected", "回件|Received"],
            [
                [
                    label(reconciliation.NAMES[v["label"]]) if r.document_id else v["label"],
                    v["key"],
                    label(EFFECT[v["severity"]]),
                    v["expected"],
                    v["actual"],
                ]
                for v in result["issues"]
            ],
            "未发现所比字段差异，仍须核实原件和签署依据。|No discrepancies in compared fields. Check original and signature.",
        ),
        table(
            "原文定位|Source text",
            ["项目|Field", "片段序号|Fragment", "原文|Value", "核对|Finding"],
            [
                [
                    label(reconciliation.NAMES[x["label"]]),
                    x["line"],
                    x["value"],
                    label("相符|Matched" if x["match"] else EFFECT["different"]),
                ]
                for x in result["trace"]
            ],
        )
        if r.document_id
        else None,
    ]


@register
class Originals(c.RailBoard):
    model = RailOriginal
    slug = a.COPY
    states = a.INCOMING
    read = READ
    title = "铁路回件与正本|Returned rail documents"
    subtitle = "查找运单、车号和数量差异。复核依据后再登记承运签认。|Reconcile references, vehicles and quantities before recording acceptance."
    noun = "回件|Return"
    columns = [
        "记录|Item",
        "运单|Bill",
        "回件号|Reply",
        "收到|Received",
        "差异项|Differences",
        "状态|Status",
    ]
    select = ("handover__note", "document", *REVIEW)
    filters = {
        "customer": ("handover__partner_id", "handover__note__plan__order__shipment__customer_id"),
        "shipment": "handover__note__plan__order__shipment_id",
        "handover": "handover_id",
    }
    search = (
        "number",
        "reference",
        "handover__note__number",
        "handover__note__reference",
        "handover__number",
        "document__number",
    )

    def query(self):
        return (
            super()
            .query()
            .defer(
                "file", "document__data", "document__text", "handover__file", "handover__coverage"
            )
        )

    def row(self, r):
        return [
            link(r, self.slug),
            link(r.handover.note, c.NOTES, "reference"),
            r.reference,
            stamp(r.received),
            len(r.findings["issues"]),
            state(r.state, self.states),
        ]

    def display(self, r):
        count = r.findings["counts"]
        return page(
            group(
                "签认凭据|Evidence",
                [
                    ("交接|Handover", link(r.handover, a.SEND)),
                    ("运单|Note", link(r.handover.note, c.NOTES)),
                    ("回件号|Receipt", r.reference),
                    ("签认方|Signatory", r.counterparty),
                    ("收到|Received", stamp(r.received)),
                    (
                        "关联单证|Document",
                        external(r.document, "documents") if r.document_id else "",
                    ),
                    ("签认及认证依据|Signature record", r.signature),
                    ("正本保管|Custody", r.custody),
                    ("另核依据|Additional checks", r.supplement),
                    ("SHA-256", r.checksum),
                    ("核对时间|Reviewed", stamp(r.approved)),
                ],
            ),
            *report(r),
            c.decisions(r),
            notes=[note("有未解决的冲突，请退回核实。|Resolve conflicts before accepting.", "warn")]
            if r.findings["blocked"]
            else [note(SCOPE)],
            metrics=[
                ("核对项|Compared", r.findings["checked"]),
                ("不符|Conflicts", count["different"]),
                ("缺少|Missing", count["missing"]),
                ("额外|Extra", count["extra"]),
                ("待补核|Verify", count["verify"]),
            ],
            extra=dict(state=r.state, blocked=r.findings["blocked"], counts=count),
        )

    def downloads(self, r):
        return (
            {} if r.document_id else {"data": ("回件原文|Returned file", r.number + "." + r.format)}
        )

    def download(self, r, key):
        return file_bytes(r), mime(r)

    @command(
        "review",
        "复核回件|Review return",
        [
            *c.DECISION,
            text(
                "supplement", "关联单证逐项核实和缺项依据|Full document and gap review", 300, False
            ),
        ],
        when=c.pending,
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        a.verify_copy(self, r, d)

    @command(
        "adopt",
        "凭回件登记签认|Record carrier signature",
        [
            instant("at", "承运方实际签认时间|Time signed by carrier"),
            proof("核实电子签认及正本归属|Verify signature and custody"),
        ],
        when=lambda r: r.state == "matched",
        style="primary",
    )
    def adopt(self, r, d):
        return a.adopt(self, r, d)
