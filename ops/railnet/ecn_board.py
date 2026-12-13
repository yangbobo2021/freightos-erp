# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review the operational delta, then release the exact approved bytes."""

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
from ..boards.forms import Lookup, choice, code, count, instant, number, proof, ref, text, xmlfile
from ..boards.freight import PARTIES, currency, ensure
from ..models import Role
from ..rail import common as c
from ..rail.models import RailNote
from . import ecn
from . import ecn_flow as flow
from .flow import digest
from .models import RailEcn, RailEcnMessage
from .telematics import timestamp
from .x12 import ENVS

READ = (*c.OFFICE, Role.AUDITOR)
REVIEW = ("author__user", "reviewer__user")
LIMIT = "按双边约定核对 ECN 1.4 车载普货。此版公开校验规则不接受箱号，请另核箱运版本。经办人通过约定渠道收发，另核授权、签名和现场交接。|ECN 1.4 wagonload profile. Published rules reject UTI numbers. Verify the container edition separately. Exchange files through agreed channels and check signatures and physical handover."
JOINT = Lookup(
    RailNote,
    ("number", "reference", "plan__order__number"),
    lambda n: n.number + " · " + n.reference,
    {"state": "accepted", "profile": "joint", "medium": "electronic"},
)
TERMS = [
    instant("conversion", "转换时刻|Reconsignment"),
    text("ship_city", "发货人城市|Consignor city", 35),
    code("ship_country", "发货人国家代码|Consignor country", 2),
    text("delivery_city", "收货人城市|Consignee city", 35),
    code("delivery_country", "收货人国家代码|Consignee country", 2),
    count("origin_uic", "发站 UIC 国码|Origin UIC country", 10, 99),
    count("boundary_uic", "转换站 UIC 国码|Boundary UIC country", 10, 99),
    count("destination_uic", "CIM 到站 UIC 国码|CIM destination UIC", 10, 99, required=False),
    code("origin_rail", "SMGS 发站铁路简称|SMGS origin rail code", 2, False),
    code("boundary_rail", "转换站铁路简称|Boundary rail code", 2),
    code("destination_rail", "SMGS 到站铁路简称|SMGS destination rail code", 2, False),
    currency("currency", "CIM 计费币种|CIM currency"),
    count("item", "SMGS 计费项|SMGS item", 1, 999999999),
    number("charged", "计费重量 kg|Chargeable kg", lo="0.1", hi="9999999999.9", places=1),
    count("km", "计费里程 km|Distance km", 1, 999999999),
    text("tariff", "运价号|Tariff number", 35),
    currency("transit", "过境运价币种|Transit currency"),
    currency("prepaid", "发货人币种|Consignor currency"),
    currency("collect", "收货人币种|Consignee currency"),
]
INFO = [
    ref("note", "已签认共同运单|Accepted note", JOINT),
    ref("partner", "交换伙伴|Partner", PARTIES),
    text("agreement", "双边协议及版本|Agreement and edition", 180),
    choice("usage", "交换环境|Environment", ENVS, default="T"),
    choice("side", "本方角色|Our role", ecn.SIDES),
    code("dossier", "十九位业务档号|Dossier number", 19),
    code("local", "本端系统码|Local system", 4),
    code("remote", "对端系统码|Partner system", 4),
    code("own", "我方承运代码|Our carrier", 4),
    code("other", "对方承运代码|Partner carrier", 4),
    *TERMS,
    proof("协议及核准依据|Authority"),
]
FILING = [
    text("identifier", "交换号|Interchange ID", 13),
    text("reference", "消息引用|Message reference", 18),
    proof(),
]
CORRECTION = [
    choice(
        "party",
        "资料所属方|Customer",
        {"Consignor": "发货人|Consignor", "Consignee": "收货人|Consignee"},
    ),
    choice(
        "field",
        "更正栏|Field",
        {
            "PostalCode": "邮编|Postal code",
            "PhoneNumber": "电话|Phone",
            "eMail": "电邮|Email",
            "AdditionalInformation": "补充信息|Additional information",
        },
    ),
    text("value", "更正内容|New value", 105),
    *FILING,
]


def alert(a):
    warnings = [note(LIMIT)]
    if a.usage == "T":
        warnings.append(note("仅供测试，不能证明实际承运。|Test exchange only.", "warn"))
    return warnings


def register_view(n):
    return table(
        "电子交接 ECN|Electronic handover",
        ["约定|Agreement", "档号|Dossier", "伙伴|Partner", "用途|Environment", "进度|Status"],
        [
            [
                link(a, flow.LINKS),
                a.dossier,
                a.partner.name,
                label(ENVS[a.usage]),
                state(a.state, flow.STATES),
            ]
            for a in n.ecn_links.select_related("partner").order_by("-pk")
        ],
    )


def side(r):
    return label("接收|Inbound" if r.inbound else "交出|Outbound")


def history(a):
    return table(
        "消息与回执|Messages",
        [
            "消息|Message",
            "方向|Flow",
            "类型|Type",
            "版|Version",
            "引用|Reference",
            "时间|Time",
            "状态|Status",
        ],
        [
            [
                link(v, flow.MAIL),
                side(v),
                v.message,
                v.edition,
                v.reference,
                stamp(v.sent or v.received),
                state(v.state, flow.STATUS),
            ]
            for v in a.messages.defer("original").order_by("-pk")[:200]
        ],
    )


def outgoing(a):
    return flow.free(a) and not flow.incoming(a)


def incoming(a):
    return flow.free(a) and flow.incoming(a)


def status_info(a):
    return dict(
        state=a.state,
        edition=a.edition,
        usage=a.usage,
        side=a.side,
        dossier=a.dossier,
        exchanged=a.exchanged,
    )


@register
class Agreements(c.RailBoard):
    model = RailEcn
    slug = flow.LINKS
    read = READ
    title = "共同运单 ECN|ECN agreements"
    subtitle = "按转换方向核对收发机构、车货和计费区间。|Reconcile participants, wagons and charging sections."
    noun = "约定|Agreement"
    select = ("note", "partner", *REVIEW)
    states = flow.STATES
    columns = [
        "约定|Agreement",
        "运单|Note",
        "伙伴|Partner",
        "档号|Dossier",
        "用途|Environment",
        "进度|Status",
    ]
    search = ("number", "note__reference", "dossier", "partner__name", "agreement", "note__number")
    filters = {
        "customer": ("partner_id", "note__plan__order__shipment__customer_id"),
        "shipment": "note__plan__order__shipment_id",
        "note": "note_id",
    }

    def row(self, a):
        return [
            link(a, self.slug),
            link(a.note, c.NOTES),
            a.partner.name,
            a.dossier,
            label(ENVS[a.usage]),
            state(a.state, self.states),
        ]

    def display(self, a):
        return page(
            group(
                "交换范围|Scope",
                [
                    ("运单|Note", link(a.note, c.NOTES)),
                    ("协议|Agreement", a.agreement),
                    ("伙伴|Partner", external(a.partner, "customers", "name")),
                    ("角色|Side", label(ecn.SIDES[a.side])),
                    ("环境|Usage", label(ENVS[a.usage])),
                    ("档号|Dossier", a.dossier),
                    ("转换方向|Direction", ecn.DIRECTION[a.note.terms["transition"]]),
                    ("本端系统与承运人|Our system and carrier", a.local + " · " + a.own),
                    ("对端系统与承运人|Their system and carrier", a.remote + " · " + a.other),
                    ("版本|Edition", a.edition if a.edition >= 0 else ""),
                    ("末次收发|Last exchange", stamp(a.last_at)),
                    ("确认时间|Acknowledged", stamp(a.exchanged)),
                    ("依据 SHA-256|Basis SHA-256", a.basis),
                    ("终止依据|Termination", a.termination.get("reference")),
                    ("经办|Actor", a.termination.get("actor")),
                ],
            ),
            history(a),
            group(
                "转换与计费|Transition and charging",
                [
                    (
                        f.label,
                        stamp(timestamp(a.terms[f.key])) if f.kind == "instant" else a.terms[f.key],
                    )
                    for f in TERMS
                    if a.terms[f.key]
                ],
            ),
            c.decisions(a),
            notes=alert(a),
            extra=status_info(a),
        )

    @command(
        "new", "建立 ECN 约定|New ECN agreement", INFO, create=True, style="primary", help=LIMIT
    )
    def setup(self, a, d):
        return flow.setup(self, d, [f.key for f in TERMS])

    @command(
        "review",
        "核准 ECN 约定|Verify ECN profile",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
        help=LIMIT,
    )
    def review(self, a, d):
        flow.approve(self, a, d)

    def header(self, a):
        choices = {k: v for k, v in flow.options(a).items() if k != "INFE"}
        return [choice("message", "消息类型|Message", choices), *FILING]

    @command(
        "prepare",
        "生成交接报文|Create message",
        "header",
        when=outgoing,
        style="primary",
        help=LIMIT,
    )
    def prepare(self, a, d):
        return flow.stage(self, a, d, False, True)

    @command(
        "correct",
        "更正联系资料|Correct contacts",
        CORRECTION,
        when=lambda a: outgoing(a) and "INFE" in flow.options(a),
    )
    def correct(self, a, d):
        return flow.stage(self, a, dict(d, message="INFE"), False, True)

    @command(
        "submit",
        "核对另制报文|Check external draft",
        [xmlfile("original", "待发原文|Original file"), proof()],
        when=outgoing,
        help=LIMIT,
    )
    def submit(self, a, d):
        return flow.stage(self, a, d, False)

    @command(
        "receive",
        "导入对方报文|Import partner file",
        [
            xmlfile("original", "收到的原文|Original file"),
            instant("received", "接收时间|Received"),
            proof("来源与验真依据|Source and authenticity"),
        ],
        when=incoming,
        style="primary",
        help=LIMIT,
    )
    def receive(self, a, d):
        return flow.stage(self, a, d, True)

    @command(
        "terminate",
        "登记协议终止|Record termination",
        c.TRACE,
        roles=LEADS,
        when=lambda a: not a.exchanged and flow.free(a),
        style="danger",
        help="核实双方授权和终止凭据，已确认交接不可撤销。|Verify cancellation with both parties. An acknowledged handover cannot be withdrawn.",
    )
    def terminate(self, a, d):
        flow.terminate(self, a, d)


def diff(r):
    root = ecn.schema.parse(r.original)
    new = ecn.flatten(root.find("ECNs/ECNConsignment"))
    prev = (
        r.agreement.messages.filter(pk__lt=r.pk, state__in=("applied", "sent"))
        .order_by("-pk")
        .first()
    )
    before = (
        ecn.flatten(ecn.schema.parse(prev.original).find("ECNs/ECNConsignment")) if prev else []
    )
    old = {path: v for path, _, v in before}
    rows = []
    for path, _, value in new:
        older = old.pop(path, None)
        if prev and value != older:
            rows.append([path, older or "", value])
    rows.extend([path, v, ""] for path, v in old.items())
    return [
        table("与前一版差异|Changes", ["字段|Field", "原值|Before", "现值|After"], rows),
        table(
            "变更记录|Change history",
            ["版|Version", "承运人|Carrier", "时间|Time"],
            [
                [v["NumberOfModifiedVersion"], v["CarrierCode"], stamp(timestamp(v["DateTime"]))]
                for v in r.facts["changes"]
            ],
        ),
        table(
            "原文字段|Submitted fields",
            ["路径|Path", "值|Value"],
            [[path, v] for path, _, v in new],
        ),
    ]


@register
class Messages(c.RailBoard):
    read = READ
    model = RailEcnMessage
    slug = flow.MAIL
    states = flow.STATUS
    title = "ECN 收发与确认|ECN messages"
    subtitle = "核对消息、逐项变化、原文和交接凭证。|Compare versions, original files and handover evidence."
    noun = "消息|Message"
    select = ("agreement", "agreement__note", "reply_to", *REVIEW)
    columns = [
        "消息|Message",
        "约定|Agreement",
        "用途|Usage",
        "方向|Flow",
        "类型|Kind",
        "引用|Reference",
        "版|Ver.",
        "处理|Status",
    ]
    search = (
        "number",
        "identifier",
        "reference",
        "message",
        "agreement__dossier",
        "agreement__note__reference",
        "agreement__number",
        "sender",
    )
    filters = {
        "agreement": "agreement_id",
        "customer": "agreement__partner_id",
        "shipment": "agreement__note__plan__order__shipment_id",
    }

    def row(self, r):
        return [
            link(r, self.slug),
            link(r.agreement, flow.LINKS),
            label(ENVS[r.usage]),
            side(r),
            r.message,
            r.reference,
            r.edition,
            state(r.state, self.states),
        ]

    def query(self):
        return super().query().defer("original")

    def display(self, r):
        a = r.agreement
        warnings = alert(a)
        if r.facts["additional"]:
            warnings.append(
                note(
                    "包含额外字段，请逐项核实授权和差异。|Review the additional fields and authority.",
                    "warn",
                )
            )
        intact = digest(r.original) == r.checksum
        if not intact:
            warnings.append(note("文件摘要不符。|Checksum mismatch.", "warn"))
        return page(
            group(
                "交接核对|Handover",
                [
                    ("约定|Agreement", link(a, flow.LINKS)),
                    ("运单|Note", link(a.note, c.NOTES)),
                    ("消息|Type", label(ecn.TYPES[r.message])),
                    ("方向|Flow", side(r)),
                    ("环境|Environment", label(ENVS[r.usage])),
                    ("档号|Dossier", a.dossier),
                    ("本次版本|Version", r.edition),
                    ("对应交接|In reply to", link(r.reply_to, self.slug) if r.reply_to_id else ""),
                    ("发送系统|Sender", r.sender),
                    ("交换号|Interchange ID", r.identifier),
                    ("消息引用|Reference", r.reference),
                    ("制单时间|Prepared", stamp(r.prepared)),
                    ("接收时间|Received", stamp(r.received) if r.inbound else ""),
                    ("交出时间|Sent", stamp(r.sent)),
                    ("经办|Actor", r.dispatch.get("actor")),
                    ("对方|Counterparty", r.dispatch.get("counterparty")),
                    ("交接引用|Handover", r.dispatch.get("reference")),
                    ("交接凭据|Evidence", r.dispatch.get("evidence")),
                    ("车号|Wagons", " · ".join(r.facts["wagons"])),
                    ("货项数|Items", r.facts["items"]),
                    ("毛重 kg|Gross kg", r.facts["gross"]),
                    ("额外字段|Additional fields", r.facts["additional"]),
                    ("SHA-256", r.checksum),
                ],
            ),
            c.decisions(r),
            *(diff(r) if intact else []),
            notes=warnings,
            extra=dict(
                message=r.message,
                edition=r.edition,
                state=r.state,
                inbound=r.inbound,
                checksum=r.checksum,
                details=r.facts,
            ),
        )

    def downloads(self, r):
        if not r.inbound and r.state not in ("ready", "sent"):
            return {}
        return {"xml": ("ECN 原文|ECN XML", r.number + "-" + r.usage + "-" + r.message + ".xml")}

    def download(self, r, key):
        ensure(digest(r.original) == r.checksum, "文件摘要不符。")
        if r.state == "ready":
            flow.verify(r)
        return r.original.encode(), "application/xml"

    @command(
        "review",
        "复核 ECN 消息|Review ECN",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
        help=LIMIT,
    )
    def review(self, r, d):
        flow.review(self, r, d)

    @command(
        "dispatch",
        "登记报文交出|Record dispatch",
        c.TRACE,
        when=lambda r: r.state == "ready",
        style="primary",
        help=LIMIT,
    )
    def dispatch(self, r, d):
        flow.dispatch(self, r, d)

    @command(
        "withdraw",
        "撤回未发报文|Withdraw draft",
        [proof()],
        when=lambda r: not r.inbound and r.state in flow.PENDING,
        style="danger",
    )
    def withdraw(self, r, d):
        flow.withdraw(self, r, d)
