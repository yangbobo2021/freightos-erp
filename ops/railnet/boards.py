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
from ..boards.forms import Lookup, choice, code, count, instant, lines, proof, ref, text, xmlfile
from ..boards.freight import PARTIES, ensure
from ..models import Role
from ..rail import common as c
from ..rail import timetable as t
from ..rail.models import RailEvent, RailTrain
from . import flow as a
from . import telematics as tel
from . import xsd
from .models import RailChannel, RailPacket

TRAINS = Lookup(
    RailTrain,
    ("number", "service", "reference"),
    lambda x: x.number + " · " + x.service,
    {"state__in": ("open", "present", "running", "finished")},
)
EVENT = Lookup(
    RailEvent,
    ("number", "reference", "call__station__code"),
    lambda e: e.number + " · " + e.reference + " · " + e.call.station.code,
    lambda q, req, r: (
        q.filter(train=r.train, kind__in=("arrive", "depart")).select_related("call__station")
        if r
        else q.none()
    ),
)
SOURCE = Lookup(
    RailPacket,
    ("number", "identifier", "message"),
    lambda x: x.number + " · " + x.identifier,
    lambda q, req, r: q.filter(channel=r, inbound=True, state__in=("checked", "adopted")).exclude(
        message__in=a.REPLIES
    ),
)
SETUP = [
    ref("train", "班列|Train", TRAINS),
    ref("partner", "交换伙伴|Partner", PARTIES),
    text("agreement", "已核交换协议|Agreement ref", 140),
    code("local", "本方机构代码|Local organisation", 4),
    code("remote", "伙伴机构代码|Partner organisation", 4),
    text("remote_name", "对方接口名|Remote LI name", 50),
    count("instance", "对方接口实例号|Remote LI instance", 1, 99),
    code("service", "运行号|Operational train number", 8),
    choice("scope", "本方报告范围|Reporting scope", tel.SOURCES, default="in"),
    text("edition", "约定报文版本|Message type version", 25, default=xsd.VERSION),
    lines(
        "locations",
        "按协议核对主位置码|Agreed primary location codes",
        [
            ref("station", "货站|Station", c.STATION),
            count("primary", "位置码|Primary code", 1, 99999),
        ],
        lo=2,
        hi=100,
    ),
    proof("注册、授权和约定依据|Registration and authority"),
]
LIMIT = "仅处理经授权的文件交接，发送与来源核实须在伙伴通道办理。|Authorised file exchange. Verify origin and transmit through the partner channel."


def enabled(r):
    return r.state == "active"


def direction(m):
    return label("接收|In" if m.inbound else "交出|Out")


def kind(m):
    return label(tel.LABELS[m.message])


def result(m):
    return label(a.RESPONSES[m.result]) if m.result else ""


def contacts(train):
    return table(
        "铁路交换约定|Exchange agreements",
        [
            "约定|Agreement",
            "伙伴|Partner",
            "本方|Local",
            "对方|Remote",
            "运行号|Train ID",
            "状态|State",
        ],
        [
            [
                link(r, a.CHANNEL),
                r.partner.name,
                r.local,
                r.remote,
                r.service,
                state(r.state, a.CHANNEL_STATES),
            ]
            for r in train.channels.select_related("partner").order_by("-pk")
        ],
    )


class Exchange(c.RailBoard):
    read = (*c.OFFICE, Role.AUDITOR)


@register
class Channels(Exchange):
    model = RailChannel
    slug = a.CHANNEL
    title = "欧洲铁路报文约定|European rail agreements"
    noun = "交换约定|Agreement"
    subtitle = "逐班核对机构、接口、运行号和位置码。|Verify organisations, interfaces, train IDs and location mappings."
    select = ("train__carrier", "partner", "author__user", "reviewer__user")
    columns = [
        "通道|Channel",
        "伙伴|Partner",
        "班列|Train",
        "本方|Local",
        "对方|Remote",
        "运行号|Train no.",
        "约定|Ref",
        "状态|State",
    ]
    search = (
        "number",
        "agreement",
        "remote",
        "local",
        "service",
        "partner__name",
        "train__number",
        "train__service",
    )
    filters = {
        "train": "train_id",
        "customer": "partner_id",
        "shipment": "train__hops__plan__order__shipment_id",
    }
    states = a.CHANNEL_STATES

    def row(self, r):
        return [
            link(r, self.slug),
            r.partner.name,
            c.train(r.train),
            r.local,
            r.remote,
            r.service,
            r.agreement,
            state(r.state, self.states),
        ]

    def display(self, r):
        p = r.profile
        locations = p["locations"]
        return page(
            group(
                "交换约定|Exchange agreement",
                [
                    ("班列|Train", c.train(r.train)),
                    ("运行号|Operational ID", r.service),
                    ("伙伴|Partner", external(r.partner, "customers", "name")),
                    ("约定|Agreement", r.agreement),
                    ("本方机构|Local", r.local),
                    ("对方机构|Remote", r.remote),
                    ("对方接口|Remote interface", p["remote_name"]),
                    ("实例|Instance", p["instance"]),
                    ("本方报告范围|Reporting scope", label(tel.SOURCES[p["scope"]])),
                    ("约定消息版本|Message edition", p["edition"]),
                    ("TD105 XSD", xsd.VERSION),
                    ("规范修订|Revision", xsd.REVISION),
                ],
            ),
            table(
                "约定位置码|Location mapping",
                ["站|Station", "国家|Country", "主位置码|Primary code"],
                [
                    [
                        c.station(s.station),
                        locations[str(s.station_id)][0],
                        str(locations[str(s.station_id)][1]).zfill(5),
                    ]
                    for s in t.calls(r.train)
                ],
            ),
            table(
                "收发记录|Messages",
                [
                    "报文|Packet",
                    "方向|Flow",
                    "类型|Type",
                    "编号|Identifier",
                    "登记|Time",
                    "状态|State",
                    "结果|Result",
                ],
                [
                    [
                        link(m, a.PACKET),
                        direction(m),
                        kind(m),
                        m.identifier,
                        stamp(m.received),
                        state(m.state, a.STATES),
                        result(m),
                    ]
                    for m in r.packets.defer("original").order_by("-pk")[:300]
                ],
            ),
            c.decisions(r),
            notes=[note(LIMIT)],
            extra=dict(state=r.state, edition=p["edition"]),
        )

    @command(
        "new",
        "新建欧洲铁路交换约定|New TEL exchange",
        SETUP,
        create=True,
        style="primary",
        help=LIMIT,
    )
    def create(self, r, d):
        return a.setup(self, d)

    @command(
        "review",
        "核对交换约定|Verify agreement",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, r, d):
        a.approve(self, r, d)

    @command("retire", "停用约定|Retire", [proof()], roles=LEADS, when=enabled, style="danger")
    def retire(self, r, d):
        a.retire(self, r, d)

    @command(
        "prepare",
        "从实绩准备报文|Prepare from event",
        [
            choice("message", "报文|Message", {k: tel.LABELS[k] for k in (tel.ACTUAL, tel.WAGONS)}),
            ref("event", "到发回执|Movement receipt", EVENT),
            proof(),
        ],
        when=lambda r: enabled(r) and r.profile["scope"] != "in",
        style="primary",
        help=LIMIT,
    )
    def prepare(self, r, d):
        return a.create(self, r, d, True)

    @command(
        "receive",
        "接收伙伴 XML|Import partner XML",
        [
            xmlfile("original", "报文原文|Original XML"),
            instant("received", "接收时间|Received at"),
            proof("来源与真实性核对|Verification of origin"),
        ],
        when=enabled,
        style="primary",
        help=LIMIT,
    )
    def receive(self, r, d):
        return a.create(self, r, d)

    @command(
        "receipt",
        "准备收件通知|Prepare receipt confirmation",
        [
            ref("reference", "原报文|Message", SOURCE),
            proof("确认收件的依据与适用条件|Confirmation and applicability"),
        ],
        when=enabled,
        help="只在符合伙伴收件通知约定时使用。|Use only when the agreed receipt conditions apply.",
    )
    def confirm(self, r, d):
        return a.create(self, r, d, True)


def observations(m):
    d = m.details
    if "errors" in d:
        return table(
            "差错|Errors",
            ["级别|Level", "编码|Code", "内容|Message"],
            [[v["severity"], v["code"], v["reason"]] for v in d["errors"]],
        )
    if "rows" not in d:
        return None
    return table(
        "通报内容|Report",
        [
            "站序|Seq",
            "站|Station",
            "车号|Vehicle",
            "事件时间|At",
            "状态码|Code",
            "运行状态|Running status",
        ],
        [
            [
                v["seq"],
                v["station"],
                v.get("wagon"),
                stamp(v["at"]),
                v["status"],
                label(tel.TYPES[v["status"]]) if m.message in (tel.ACTUAL, tel.FORECAST) else "",
            ]
            for v in d["rows"]
        ],
    )


def processing(m):
    return table(
        "伙伴回复|Partner responses",
        [
            "依据|Ref",
            "回执|Notice",
            "对方|Party",
            "时间|At",
            "含义|Effect",
            "经办|Operator",
            "核查记录|Evidence",
        ],
        [
            [
                v.reference,
                link(v.notice, a.PACKET) if v.notice_id else "",
                v.counterparty,
                stamp(v.at),
                label(a.RESPONSES[v.decision]),
                v.actor.user.username,
                v.evidence,
            ]
            for v in m.decisions.select_related("actor__user", "notice")
            .defer("notice__original")
            .order_by("-at")
        ],
    )


def can_adopt(m):
    return (
        m.inbound
        and m.message == tel.ACTUAL
        and m.state == "checked"
        and m.details.get("status") == "1"
        and m.details["rows"][0]["status"] != "05"
    )


@register
class Packets(Exchange):
    model = RailPacket
    slug = a.PACKET
    title = "欧洲铁路收发|European rail messages"
    noun = "报文|Message"
    subtitle = "分别核对传输确认、处理差错、业务结论和可采纳的实绩。|Distinguish delivery to interface, processing issues, response and actuals."
    states = a.STATES
    select = ("channel__train", "reference", "author__user", "reviewer__user", "by__user", "event")
    columns = [
        "报文|Packet",
        "班列|Train",
        "方向|Flow",
        "类型|Message",
        "编号|ID",
        "收录|Recorded",
        "状态|State",
        "业务结果|Outcome",
    ]
    search = (
        "number",
        "message",
        "identifier",
        "channel__train__number",
        "sender",
        "recipient",
        "dispatch",
        "reference__identifier",
    )
    filters = {
        "channel": "channel_id",
        "train": "channel__train_id",
        "customer": "channel__partner_id",
        "shipment": "channel__train__hops__plan__order__shipment_id",
    }

    def query(self):
        return super().query().defer("original", "reference__original")

    def row(self, r):
        return [
            link(r, self.slug),
            c.train(r.channel.train),
            direction(r),
            kind(r),
            r.identifier,
            stamp(r.received),
            state(r.state, self.states),
            result(r),
        ]

    def display(self, r):
        return page(
            group(
                "消息标识|Message identity",
                [
                    ("约定|Agreement", link(r.channel, a.CHANNEL)),
                    ("班列|Train", c.train(r.channel.train)),
                    ("方向|Flow", direction(r)),
                    ("类型|Type", kind(r)),
                    ("类型码|Code", r.message),
                    ("版本|Version", r.edition),
                    ("消息标识|Identifier", r.identifier),
                    ("发方|From", r.sender),
                    ("收方|To", r.recipient),
                    (
                        "原报时间|Original message time"
                        if r.message == tel.ACK
                        else "生成|Created",
                        stamp(r.prepared),
                    ),
                    ("接收或登记时间|Received or prepared", stamp(r.received)),
                    ("关联消息|Related", link(r.reference, a.PACKET) if r.reference_id else ""),
                    ("回执或修订标记|Status code", r.details.get("status", "")),
                    ("到发回执|Movement receipt", r.event.number if r.event_id else ""),
                    ("SHA-256", r.checksum),
                ],
            ),
            observations(r),
            table(
                "同站更正或冲突 · 请独立核对|Corrections or conflicting reports",
                ["报文|Message", "编号|Reference", "标记|Status", "接收|Received"],
                [
                    [
                        link(other, a.PACKET),
                        other.identifier,
                        label(tel.STATUS[other.details["status"]]),
                        stamp(other.received),
                    ]
                    for other in a.conflicts(r)
                ],
            ),
            group(
                "对外交接|Hand-off",
                [
                    ("交出|Handed", stamp(r.sent)),
                    ("外部编号|External reference", r.dispatch),
                    ("经办|Operator", r.by.user.username if r.by_id else ""),
                    ("凭据|Evidence", r.proof),
                    ("接口确认|Technical response", label(a.RESPONSES[r.ack]) if r.ack else ""),
                    ("处理结果|Outcome", result(r)),
                ],
            )
            if not r.inbound
            else None,
            processing(r),
            c.decisions(r),
            notes=[
                note(
                    "接口收到不代表后台处理成功或已获放行。|A technical ACK does not certify processing or clearance."
                )
            ],
            extra=dict(
                state=r.state,
                kind=r.message,
                result=r.result,
                ack=r.ack,
                event=r.event_id,
                checksum=r.checksum,
            ),
        )

    def downloads(self, r):
        suffix = (
            "原文|Original XML"
            if r.inbound
            else "报文 XML|Message XML"
            if r.state in ("ready", "sent", "accepted", "failed")
            else "核对稿 XML|Review copy XML"
        )
        return {
            "xml": (
                suffix,
                r.number + "-" + r.message + ("-review" if "核对稿" in suffix else "") + ".xml",
            )
        }

    def download(self, r, key):
        ensure(a.digest(r.original) == r.checksum, "请核对原文摘要。")
        return r.original.encode(), "application/xml"

    @command(
        "review",
        "核对铁路报文|Verify message",
        c.DECISION,
        when=c.pending,
        roles=LEADS,
        style="primary",
        help="核实来源、正文、关联与约定。伙伴回执经核实更新原报文。|Check origin, payload, correlation and terms. Reviewed replies update the original.",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "withdraw",
        "撤回待交报文|Withdraw",
        [proof()],
        when=lambda r: not r.inbound and r.state in ("draft", "ready"),
        style="danger",
    )
    def withdraw(self, r, d):
        a.withdraw(self, r, d)

    @command(
        "dispatch",
        "登记对外交出|Record dispatch",
        [c.AT, c.REF, proof()],
        when=lambda r: r.state == "ready",
        style="primary",
        help=LIMIT,
    )
    def dispatch(self, r, d):
        a.dispatch(self, r, d)

    @command(
        "settle",
        "核实业务回执|Verify business reply",
        [
            choice("decision", "答复|Outcome", {k: a.RESPONSES[k] for k in ("accept", "decline")}),
            *c.TRACE,
        ],
        roles=LEADS,
        when=lambda r: r.state == "sent",
    )
    def settle(self, r, d):
        a.settle(self, r, d)

    @command(
        "adopt",
        "按报文登记到发|Post reported movement",
        [count("wagons", "已核车数|Verified wagon count", 0, 9999), proof()],
        when=can_adopt,
        roles=c.DISPATCH,
        style="primary",
        help="核对原文和实际车数。按班列现状重新验证，到发会入实绩。|Verify source and actual count. Rechecks operations before posting.",
    )
    def adopt(self, r, d):
        a.adopt(self, r, d)
