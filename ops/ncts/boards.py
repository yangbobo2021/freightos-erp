# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local preparation and evidence inbox for a reviewed CTC exchange."""

import re

from ..access import LEADS, revise
from ..boards.base import command, group, label, link, note, page, register, stamp, state, table
from ..boards.forms import Lookup, area, choice, code, flag, instant, proof, ref, text, xmlfile
from ..boards.freight import ensure
from ..controls.registers import CODES, REVIEW, independent
from ..regions import TIME_ZONES
from ..tariff.books import CustomsBoard
from ..transit.coverage import FILES, MOVES
from ..transit.models import TransitMovement
from ..transit.process import EVENTS, FINAL
from . import bridge, protocol, schema
from .bridge import CHANNEL, PACKET, STATES
from .models import TransitChannel, TransitMessage

TRIPS = Lookup(
    TransitMovement,
    ("number", "reference", "mrn"),
    lambda r: f"{r.reference} · {r.number} · {r.mrn}",
    lambda q, req, obj: q.filter(guarantee__program="ncts").exclude(
        state__in=(*FINAL, "draft", "denied", "discharged")
    ),
)
LIMIT = "按 NCTS 第六阶段 60.4.16 准备和核查 XML。仅记录授权系统中实际发生的递交和机关决定。不要上传访问码。|Prepare and validate Phase 6 XML. Record actual external events only. Exclude access codes."
APPROVE = [
    choice("decision", "决定|Decision", REVIEW),
    proof("业务、报文与外部凭证核实|Business, message and external evidence"),
]
OUT = [text("identifier", "唯一消息编号|Message ID", 35), proof()]


def party(c):
    r = c.movement
    ensure(
        r.state not in (*FINAL, "draft", "denied", "discharged") and r.guarantee.program == "ncts",
        "请核对当前转关状态与程序。",
    )
    ensure(c.local != c.remote, "收发方不得相同。")
    ensure(
        len(r.reference) <= 22
        and all(
            re.fullmatch("[A-Z]{2}[A-Z0-9]{6}", a)
            for a in (r.departure_office, r.destination_office)
        ),
        "请核对 LRN 和八位关区代码。",
    )
    ensure(len(r.guarantee.holder_code) <= 17, "请核对过境持有人识别号。")


def enabled(c):
    return c.state == "active" and c.movement.state not in FINAL


def flow(m):
    return label("收件|Inbound" if m.inbound else "发件|Outbound")


@register
class Channels(CustomsBoard):
    slug = CHANNEL
    model = TransitChannel
    title = "NCTS 过境通信|NCTS exchanges"
    noun = "通信资料|Exchange"
    subtitle = "管理每笔转关的报文收发方、抵达与卸货交接。|Confirm message parties and prepare arrival notifications and unloading remarks."
    select = ("movement__guarantee", "author__user", "reviewer__user")
    states = CODES
    columns = [
        "编号|Exchange",
        "转关|Transit",
        "LRN",
        "MRN",
        "我方|Local",
        "对方|Remote",
        "目的地交易方|Destination trader",
        "状态|State",
    ]
    search = ("number", "movement__reference", "movement__mrn", "local", "remote", "trader")
    filters = {"movement": "movement_id", "shipment": "movement__loads__shipment_id"}

    def row(self, c):
        r = c.movement
        return [
            link(c, CHANNEL),
            link(r, FILES),
            r.reference,
            r.mrn,
            c.local,
            c.remote,
            c.trader,
            state(c.state, CODES),
        ]

    def overview(self, q):
        return page(notes=[note(LIMIT)])

    def display(self, c):
        r = c.movement
        return page(
            group(
                "通信范围|Scope",
                list(zip(self.columns, self.row(c), strict=True))
                + [
                    ("办理状态|Movement", state(r.state, MOVES)),
                    ("办理时区|Local time zone", c.zone),
                    ("简化程序授权|Authorization", c.authorization),
                    ("发起人|Owner", c.author.user.username),
                    ("依据|Evidence", c.evidence),
                    ("核验人|Reviewer", c.reviewer.user.username if c.reviewer_id else ""),
                    ("结论|Decision", c.decision),
                ],
            ),
            table(
                "消息|Messages",
                [
                    "报文|Packet",
                    "方向|Direction",
                    "类型|Type",
                    "外部标识|Identification",
                    "时间|Effective",
                    "状态|State",
                ],
                [
                    [
                        link(x, PACKET),
                        flow(x),
                        x.message_type,
                        x.identifier,
                        stamp(x.effective),
                        state(x.state, STATES),
                    ]
                    for x in c.packets.defer("original").order_by("-pk")
                ],
            ),
            notes=[note(LIMIT)],
            extra=dict(state=c.state, transit=r.state),
        )

    @command(
        "new",
        "登记过境通信|New exchange",
        [
            ref("movement", "转关|Transit movement", TRIPS),
            text("local", "我方消息标识|Local endpoint", 35),
            text("remote", "对方消息标识|Partner endpoint", 35),
            code("trader", "目的地交易方识别号|Trader at destination", 17),
            choice("zone", "报文时间所属时区|Message time zone", {z: z for z in TIME_ZONES}),
            text("authorization", "简化程序授权参考号|Simplification authorization", 35, False),
            proof(),
        ],
        create=True,
        style="primary",
        help=LIMIT,
    )
    def new(self, r, d):
        party(TransitChannel(**d))
        ensure(
            not self.query().filter(movement=d["movement"], state__in=("active", "draft")).exists(),
            "该转关已有通信资料。",
        )
        return self.add(TransitChannel, "CTC", author=self.req.member, **d)

    @command(
        "review",
        "核准通信|Review exchange",
        APPROVE,
        roles=LEADS,
        when=lambda c: c.state == "draft",
        help="启用后，适用的受理、许可、放行和核销必须通过此处的回执复核。|Activation requires applicable acceptance, release and discharge notices through this exchange.",
    )
    def review(self, c, d):
        independent(self, c)
        if d["decision"] == "accept":
            party(c)
            schema.verify(schema.data())
            revise(c.movement)
        revise(
            c,
            state="active" if d["decision"] == "accept" else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "receive",
        "导入过境回执|Import transit notice",
        [
            xmlfile("original", "NCTS 回执 XML|NCTS notice XML"),
            instant("effective", "事件实际生效时间|Event effective at"),
            instant("received", "实际接收时间|Received at"),
            proof("来源与真实性核实|Origin and authenticity checks"),
        ],
        when=enabled,
        style="primary",
        help=LIMIT,
    )
    def receive(self, c, d):
        return bridge.register(self, c, d)

    @command(
        "arrive",
        "准备抵达通知 IE007|Prepare IE007",
        [
            *OUT,
            instant("at", "实际抵达|Arrival"),
            flag("simplified", "获准简化程序|Authorized simplification"),
            code("auth_type", "简化授权类型|Authorization type", 4, False),
            code("location_kind", "场所类别码|Location type", 1),
            choice(
                "qualifier",
                "场所标识|Identification",
                {"U": "UN/LOCODE", "V": "关区编号|Office code", "Y": "授权编号|Authorization"},
            ),
            text("location_auth", "地点授权编号|Location authorization", 35, False),
            text("additional", "补充标识|Additional identifier", 8, False),
        ],
        when=lambda c: enabled(c) and c.movement.state == "moving",
        help=LIMIT,
    )
    def arrive(self, c, d):
        return bridge.register(self, c, d, protocol.ARRIVAL)

    @command(
        "unloaded",
        "准备卸货报告 IE044|Prepare IE044",
        [*OUT, area("note", "卸货备注|Unloading remark", 512)],
        when=lambda c: enabled(c) and c.movement.state == "tallied",
        help="仅用于已核卸、无差异的整票。|For reconciled consignments without discrepancies.",
    )
    def unloaded(self, c, d):
        return bridge.register(self, c, d, protocol.UNLOADING)


@register
class Messages(CustomsBoard):
    slug = PACKET
    model = TransitMessage
    title = "NCTS 消息核验|NCTS message review"
    noun = "过境报文|Transit message"
    subtitle = "复核原始资料与收发范围，按实际回执更新转关及异常。|Check IDs, source documents and the extent of each authority decision."
    columns = [
        "编号|Message",
        "转关|Transit",
        "方向|Direction",
        "类型|Type",
        "消息标识|Identifier",
        "事件时间|Effective",
        "处理|Action",
        "状态|State",
    ]
    states = STATES
    select = (
        "channel__movement__guarantee",
        "event",
        "author__user",
        "reviewer__user",
        "clerk__user",
    )
    filters = {
        "channel": "channel_id",
        "movement": "channel__movement_id",
        "shipment": "channel__movement__loads__shipment_id",
    }
    search = (
        "number",
        "identifier",
        "message_type",
        "channel__movement__reference",
        "channel__movement__mrn",
    )

    def query(self):
        return super().query().defer("original")

    def row(self, m):
        return [
            link(m, PACKET),
            link(m.channel.movement, FILES),
            flow(m),
            m.message_type,
            m.identifier,
            stamp(m.effective),
            label(EVENTS[m.details["action"]]),
            state(m.state, STATES),
        ]

    def display(self, m):
        f = m.details
        r = m.channel.movement
        release = protocol.RELEASE.get(f["release"])
        warnings = []
        if f["action"] in ("hold", "incident"):
            warnings.append(
                note(
                    "本消息需要暂停核查，不能据此整票放行。|Investigate this notice. It cannot release all goods.",
                    "warning",
                )
            )
        if not m.inbound:
            warnings.append(note(LIMIT))
        return page(
            group(
                "消息核对|Notice",
                list(zip(self.columns, self.row(m), strict=True))
                + [
                    ("通信|Exchange", link(m.channel, CHANNEL)),
                    ("当前状态|Movement", state(r.state, MOVES)),
                    ("发送方|From", m.sender),
                    ("接收方|To", m.recipient),
                    ("制单时间|Prepared", m.prepared + " · " + m.channel.zone),
                    ("接收或建档|Received or created", stamp(m.received)),
                    ("关联标识|Correlation", f["correlation"]),
                    ("LRN", f["lrn"]),
                    ("MRN", f["mrn"]),
                    ("关区|Office", f["office"]),
                    ("持有人|Holder", f["holder"]),
                    ("目的交易方|Destination trader", f["trader"]),
                    ("放行指示|Release indicator", label(release) if release else ""),
                    ("核验规范|XSD", m.spec),
                    ("SHA-256", m.checksum),
                ],
            ),
            group(
                "凭证与交接|Evidence",
                [
                    ("经办人|Owner", m.author.user.username),
                    ("来源|Source", m.evidence),
                    ("复核人|Reviewer", m.reviewer.user.username if m.reviewer_id else ""),
                    ("判断|Decision", m.decision),
                    ("实际交接人|Clerk", m.clerk.user.username if m.clerk_id else ""),
                    ("实际交接|Handed off", stamp(m.handed)),
                    ("外部编号|External ID", m.external),
                    ("凭证|Proof", m.proof),
                    ("转关事件|Event", m.event.identifier if m.event_id else ""),
                ],
            ),
            group("外部说明|Authority details", [(k, v) for k, v in f["summary"].items()])
            if f["summary"]
            else None,
            table(
                "字段问题|Functional errors",
                ["位置|Pointer", "编码|Code", "原因|Reason"],
                [[x["errorPointer"], x["errorCode"], x["errorReason"]] for x in f["errors"]],
            )
            if f["errors"]
            else None,
            group("已生成 XML · 待核准|XML awaiting review", [("报文|Message", m.original)])
            if not m.inbound and m.state == "draft"
            else None,
            notes=warnings,
            extra=dict(
                state=m.state,
                type=m.message_type,
                inbound=m.inbound,
                release=f["release"],
                action=f["action"],
            ),
        )

    def downloads(self, m):
        if not m.inbound and m.state not in ("checked", "handed", "returned"):
            return {}
        return {
            "xml": (
                "原始 XML|Source XML" if m.inbound else "交接 XML|Handover XML",
                f"{m.number}-{m.message_type}.xml",
            )
        }

    def download(self, m, key):
        if not m.inbound and m.state == "checked":
            bridge.recheck(m)
        return m.original.encode(), "application/xml"

    @command(
        "review",
        "复核过境消息|Review message",
        APPROVE,
        roles=LEADS,
        when=lambda m: m.state == "draft",
        style="primary",
        help="批准回执后，系统将根据消息含义登记内部事件。|Accepting a notice records its corresponding event.",
    )
    def review(self, m, d):
        bridge.review(self, m, d)

    @command(
        "confirm",
        "登记实际交接|Record external handover",
        [
            instant("handed", "交接时间|Handed off"),
            text("external", "外部编号|External ID"),
            proof(),
        ],
        when=lambda m: m.state == "checked",
        style="primary",
    )
    def confirm(self, m, d):
        bridge.handoff(self, m, d)

    @command(
        "withdraw",
        "取消待交接|Withdraw pending handover",
        [proof()],
        roles=LEADS,
        when=lambda m: m.state == "checked",
    )
    def withdraw(self, m, d):
        from .bridge import task

        revise(m, state="rejected", reason=d["evidence"])
        task(self, m)
