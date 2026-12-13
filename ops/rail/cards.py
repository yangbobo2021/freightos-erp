# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, revise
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
from ..boards.forms import choice, code, count, day, flag, lines, location, proof, ref, text
from ..boards.freight import CATEGORIES, PARTIES, ensure, qty
from ..boards.freight import amount_text as num
from ..controls.registers import CODES
from . import common as c
from . import equipment as a
from . import timetable as t
from .models import RailOrder, RailStation, RailWagon, WagonRenewal
from .stay_board import stay_register

REVIEWED = ("author__user", "reviewer__user")
TERM = [
    code("reference", "合同或凭证|Contract or certificate", 100),
    day("end", "授权截止|Use through"),
    day("inspection", "检验有效至|Inspection through"),
]


def scope(r):
    return table(
        "准入货类|Cargo scope", ["类别|Category"], [[label(CATEGORIES[k])] for k in r.categories]
    )


@register
class Stations(c.RailBoard):
    slug = c.STATIONS
    model = RailStation
    title = "铁路货站|Rail stations"
    noun = "货站|Station"
    subtitle = "区分货运站、专用线和换装节点，核实办理能力和时限。|Verify station identity, freight facilities and connection times."
    columns = [
        "站码|Station",
        "路网|Network",
        "名称|Name",
        "地点|Location",
        "运营方|Operator",
        "轨距 mm|Gauge mm",
        "最少交接 min|Connection min",
        "状态|State",
    ]
    select = ("operator", *REVIEWED)
    filters = {"customer": "operator_id", "place": "place"}
    search = c.STATION.fields
    states = CODES

    def row(self, r):
        return [
            link(r, self.slug, "code", r.number),
            r.network,
            r.name,
            r.place,
            r.operator.name,
            " / ".join(map(str, r.gauges)),
            r.transfer,
            state(r.state, CODES),
        ]

    def display(self, r):
        return page(
            group(
                "货站登记|Registration",
                [
                    ("路网|Network", r.network),
                    ("站码|Station", r.code),
                    ("站名|Name", r.name),
                    ("地点|Location", r.place),
                    ("时区|Time zone", r.zone),
                    ("地址|Address", r.address),
                    ("专用线|Siding", r.yard),
                    ("运营方|Operator", external(r.operator, "customers", "name")),
                    ("轨距 mm|Gauge mm", " · ".join(map(str, r.gauges))),
                    ("最短交接 min|Minimum connection min", r.transfer),
                ],
            ),
            table(
                "办理业务|Services", ["业务|Service"], [[label(c.SERVICES[k])] for k in r.services]
            ),
            scope(r),
            table(
                "在站车皮|Wagons here",
                ["车号|Wagon", "车种|Kind", "接管方|Holder", "停用|Held"],
                [
                    [c.wagon(x), label(c.KINDS[x.kind]), x.holder, x.held]
                    for x in r.wagons.order_by("serial")[:120]
                ],
            ),
            table(
                "班列到发|Train calls",
                [
                    "班列|Train",
                    "站序|Stop",
                    "到达或开始|Arrival",
                    "发车或结束|Departure",
                    "状态|Status",
                ],
                [
                    [
                        c.train(x.train),
                        x.seq,
                        c.here(r, x.start),
                        c.here(r, x.end),
                        state(x.train.state, t.STATES),
                    ]
                    for x in r.calls.exclude(train__state__in=t.DORMANT)
                    .select_related("train")
                    .order_by("start")[:120]
                ],
            ),
            c.decisions(r),
            extra=dict(state=r.state),
        )

    @command(
        "new",
        "登记货运站|Register station",
        [
            code("network", "路网或登记机构|Network", 40),
            code("code", "站码|Station code", 50),
            text("name", "站名|Station name", 140),
            ref("operator", "运营企业|Operator", PARTIES),
            location("place", "营业地点|Location code"),
            c.ZONE,
            text("address", "地址|Address", 250),
            text("yard", "专用线|Siding", 120, False),
            count("transfer", "最短交接分钟|Min transfer minutes", 0, 43200),
            lines("gauges", "办理轨距|Track gauges", [c.GAUGE], hi=20),
            lines(
                "services",
                "办理业务|Services",
                [choice("service", "类别|Service", c.SERVICES)],
                hi=len(c.SERVICES),
            ),
            c.CARGO,
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return a.add_station(self, d)

    @command(
        "review",
        "核实货站|Verify station",
        c.DECISION,
        when=c.pending,
        roles=LEADS,
        style="primary",
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "withdraw",
        "停用货站|Retire station",
        [proof()],
        roles=LEADS,
        when=c.approved,
        style="danger",
    )
    def withdraw(self, r, d):
        ensure(not r.calls.exclude(train__state__in=t.DORMANT).exists(), "货站已有待审或在用班列。")
        ensure(
            not r.departing_orders.exclude(state__in=("void", "done")).exists()
            and not r.arriving_orders.exclude(state__in=("void", "done")).exists(),
            "货站仍有铁路委托。",
        )
        via = (
            RailOrder.objects.filter(workspace=self.ws)
            .exclude(state__in=("void", "done"))
            .values_list("corridor", flat=True)
            .iterator()
        )
        ensure(not any(r.pk in members for members in via), "货站已指定为铁路委托经由站。")
        ensure(not r.wagons.exists(), "站内尚有车皮，请先办理交接。")
        revise(r, state="withdrawn", reason=d["evidence"])


@register
class Wagons(c.RailBoard):
    slug = c.WAGONS
    model = RailWagon
    title = "车皮与交接|Wagons & custody"
    noun = "车皮|Wagon"
    subtitle = "核对车号、使用权、商用能力和当前所在站。|Track identities, rights, commercial capacity and custody."
    columns = [
        "车号|Wagon",
        "车种|Kind",
        "权属|Tenure",
        "所在站|At",
        "轨距|Gauge",
        "载重 kg|Payload kg",
        "可用至|Through",
        "状态|State",
        "停用|Held",
    ]
    states = CODES
    select = ("owner", "station", *REVIEWED)
    search = (*c.WAGON.fields, "reference", "identity", "authority")
    filters = {"customer": "owner_id", "kind": "kind", "station": "station_id"}
    write = c.DISPATCH

    def row(self, r):
        return [
            c.wagon(r),
            label(c.KINDS[r.kind]),
            label(c.TENURES[r.tenure]),
            c.station(r.station),
            r.gauge,
            num(r.payload),
            min(r.end, r.inspection),
            state(r.state, CODES),
            r.held,
        ]

    def display(self, r):
        return page(
            group(
                "登记与使用权|Registration and rights",
                [
                    ("规则|Numbering", label(c.SCHEMES[r.scheme])),
                    ("登记机关|Registry", r.authority),
                    ("车号|Wagon", r.serial),
                    ("所有权人|Owner", external(r.owner, "customers", "name")),
                    ("关系|Tenure", label(c.TENURES[r.tenure])),
                    ("凭证|Authority", r.reference),
                    ("开始|From", r.start),
                    ("截止|Through", r.end),
                    ("检验有效至|Inspection through", r.inspection),
                    ("当前站|Location", c.station(r.station)),
                    ("保管方|Holder", r.holder),
                    ("最近实绩|Last report", stamp(r.last_at)),
                    ("停用|Held", r.held),
                ],
            ),
            group(
                "核准能力|Commercial limits",
                [
                    ("车型|Model", r.model),
                    ("车种|Kind", label(c.KINDS[r.kind])),
                    ("轨距 mm|Gauge mm", r.gauge),
                    ("空重 kg|Tare kg", num(r.tare)),
                    ("标记载重 kg|Payload kg", num(r.payload)),
                    ("容积 m³|Volume m³", num(r.volume)),
                    ("车长 m|Length m", num(r.length)),
                    ("允许合装|Shared", r.shared),
                    ("可用箱位组合|Approved layouts", " / ".join("+".join(x) for x in r.patterns)),
                ],
            ),
            scope(r),
            stay_register(wagon=r),
            table(
                "接管轨迹|Custody history",
                [
                    "时间|Actual",
                    "事件|Event",
                    "上站|From",
                    "本站|To",
                    "交接方|Party",
                    "回执|Reference",
                    "经办人|Operator",
                    "依据|Evidence",
                ],
                [
                    [
                        stamp(x.at),
                        label(c.EVENTS[x.kind]),
                        c.station(x.origin),
                        c.station(x.station),
                        x.counterparty,
                        x.reference,
                        x.actor.user.username,
                        x.evidence,
                    ]
                    for x in r.events.select_related("origin", "station", "actor__user").order_by(
                        "-at", "-pk"
                    )[:200]
                ],
            ),
            table(
                "续期|Extensions",
                [
                    "申请|Request",
                    "凭证|Document",
                    "使用截止|Through",
                    "检验截止|Inspection",
                    "状态|Status",
                ],
                [
                    [link(x, c.RIGHTS), x.reference, x.end, x.inspection, state(x.state, CODES)]
                    for x in r.renewals.order_by("-pk")
                ],
            ),
            table(
                "班列安排|Train assignments",
                [
                    "班列|Train",
                    "车序|Position",
                    "起站|From",
                    "开始|From",
                    "终站|To",
                    "结束|To",
                    "状态|Status",
                ],
                [
                    [
                        c.train(x.train),
                        x.position,
                        c.station(x.first.station),
                        c.here(x.first.station, x.first.start),
                        c.station(x.last.station),
                        c.here(x.last.station, x.last.end),
                        state(x.state, t.SLOTS),
                    ]
                    for x in t.bookings(r.slots.all()).order_by("-first__start")[:120]
                ],
            ),
            c.decisions(r),
            notes=[
                note(
                    "运行及装载按承运人和现场核准执行。车号仅核对格式。|Operator authorisation required. Number checks cover format only."
                )
            ],
            extra=dict(
                state=r.state, serial=r.serial, station=r.station_id, held=r.held, end=str(r.end)
            ),
        )

    @command(
        "new",
        "登记车皮|Register wagon",
        [
            choice("scheme", "车号体系|Numbering", c.SCHEMES),
            code("authority", "登记机关或路网|Registry", 48),
            code("serial", "车号|Vehicle number", 60),
            ref("owner", "所有权人|Owner", PARTIES),
            choice("tenure", "使用关系|Tenure", c.TENURES),
            choice("kind", "车种|Kind", c.KINDS),
            text("model", "车型|Model", 60),
            c.GAUGE,
            qty("tare", "自重 kg|Tare kg"),
            qty("payload", "标记载重 kg|Payload kg"),
            qty("volume", "可用容积 m³|Usable volume m³", 0),
            qty("length", "车长 m|Length m"),
            flag("shared", "允许同类货合装|Share compatible cargo"),
            day("start", "使用开始|Rights from"),
            *TERM,
            c.CARGO,
            lines(
                "patterns",
                "核准箱位组合|Approved container layouts",
                [code("pattern", "箱型组合|Layout", 100)],
                lo=0,
                hi=50,
                hint="按核准组合填写，如 20GP+20GP。非装箱车辆留空。|Enter approved combinations, e.g. 20GP+20GP. Leave blank for conventional freight.",
            ),
            proof("使用、检验和限额凭证|Rights, inspection and limits"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return a.add_wagon(self, d)

    @command(
        "review", "核准车皮|Review wagon", c.DECISION, when=c.pending, roles=LEADS, style="primary"
    )
    def review(self, r, d):
        a.review(self, r, d)

    @command(
        "receive",
        "接管在站车皮|Take over at station",
        [ref("station", "所在货站|Station", c.STATION), *c.TRACE],
        when=lambda w: c.approved(w) and not w.station_id and not w.held,
        style="primary",
    )
    def receive(self, r, d):
        a.custody(self, r, "receive", d)

    @command(
        "handover",
        "同站交接|Handover at station",
        c.TRACE,
        when=lambda w: c.approved(w) and w.station_id and not w.held,
    )
    def handover(self, r, d):
        a.custody(self, r, "handover", d)

    @command(
        "release", "交还车皮|Return wagon", c.TRACE, when=lambda w: c.approved(w) and w.station_id
    )
    def release(self, r, d):
        a.custody(self, r, "release", d)

    @command("hold", "停用车皮|Place on hold", c.TRACE, when=lambda w: c.approved(w) and not w.held)
    def hold(self, r, d):
        a.custody(self, r, "hold", d)

    @command(
        "resume",
        "复核恢复|Review reinstatement",
        c.TRACE,
        roles=LEADS,
        when=lambda w: c.approved(w) and w.held,
    )
    def resume(self, r, d):
        a.custody(self, r, "resume", d)

    @command("renew", "申请车皮续期|Request extension", [*TERM, proof()], when=c.approved)
    def renew(self, r, d):
        return a.renew(self, r, d)

    @command(
        "withdraw",
        "注销车皮|Retire record",
        [proof()],
        roles=LEADS,
        when=lambda w: c.approved(w) and not w.station_id,
        style="danger",
    )
    def withdraw(self, r, d):
        ensure(not r.slots.filter(state__in=t.RESERVED).exists(), "车皮已有在用班列。")
        ensure(not r.held and not r.renewals.filter(state="draft").exists(), "尚有停用或续期事项。")
        revise(r, state="withdrawn", reason=d["evidence"])
        a.alert(self, r)


@register
class Extensions(c.RailBoard):
    slug = c.RIGHTS
    model = WagonRenewal
    title = "车皮续期|Wagon extensions"
    subtitle = "核实车皮使用凭证的延长和检验时效。|Review extended rights and inspection validity."
    noun = "续期申请|Request"
    select = ("wagon", *REVIEWED)
    states = CODES
    search = ("number", "wagon__serial", "reference")
    filters = {"customer": "wagon__owner_id", "wagon": "wagon_id"}
    columns = [
        "申请|Request",
        "车号|Wagon",
        "凭证|Certificate",
        "截止|Through",
        "检验|Inspection",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            c.wagon(r.wagon),
            r.reference,
            r.end,
            r.inspection,
            state(r.state, CODES),
        ]

    def display(self, r):
        return page(
            group(
                "期限对照|Validity",
                [
                    ("车号|Wagon", c.wagon(r.wagon)),
                    ("原凭证|Previous", r.original["reference"]),
                    ("原期限|Previously through", r.original["end"]),
                    ("原检验截止|Prior inspection through", r.original["inspection"]),
                    ("凭证|Reference", r.reference),
                    ("新期限|New end", r.end),
                    ("检验截止|Inspection through", r.inspection),
                ],
            ),
            c.decisions(r),
            extra=dict(state=r.state),
        )

    @command(
        "review",
        "核准车皮续期|Review extension",
        c.DECISION,
        roles=LEADS,
        when=c.pending,
        style="primary",
    )
    def review(self, r, d):
        a.approval(self, r, d)
