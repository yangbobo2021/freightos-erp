# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from ..access import LEADS, OPERATIONS, revise
from ..boards.base import (
    Board,
    cell,
    command,
    external,
    link,
    state,
    table,
)
from ..boards.forms import (
    Lookup,
    choice,
    code,
    count,
    instant,
    lines,
    location,
    proof,
    ref,
    text,
)
from ..boards.freight import PARTIES, country, ensure
from ..models import Role
from ..regions import TIME_ZONES
from .capacity import CALLS, KINDS, PORTS, ROUTE, SAILINGS, Capacity, dimensions, extract
from .models import ACTIVE, PortCall, PortChange, SlotRule, Voyage

LINE_TEAM = (*OPERATIONS, Role.DISPATCH, Role.SERVICE)
PORT_INPUT = [
    location("port", "挂靠港|Port"),
    text("terminal", "码头|Terminal"),
    text("berth", "泊位|Berth", 80, False),
    ref("agent", "当地代理|Agent", PARTIES),
    choice("zone", "港区时区|Port time zone", {z: z for z in TIME_ZONES}),
    instant("cutoff", "进港截点|Cargo cutoff", False),
    instant("eta", "计划到港|Arrival"),
    instant("etd", "计划离港|Departure"),
]
IDENTITY = [
    text("vessel", "船名|Vessel", 100),
    code("registry", "船舶登记号|Vessel registration", 32),
    text("voyage", "航次号|Voyage", 40),
]
BASE_FIELDS = [
    ref("principal", "委托人|Principal", PARTIES),
    text("line", "承运人|Line", 100),
    text("schedule", "航线代码|Service", 60),
    *IDENTITY,
]
OVER = count("overbook", "允许有条件超订 %|Standby allowance %", 0, 100, default=0)
SEQUENCE = lines("calls", "依次挂靠|Port rotation", PORT_INPUT, lo=2, hi=60)
SHIPMENTS = Lookup(
    Voyage,
    ("number", "line", "vessel", "voyage", "schedule", "calls__port"),
    lambda v: f"{v.number} · {v.vessel} / {v.voyage} · {v.schedule}",
    {"state__in": ["published", "sailing"]},
)


def times(c):
    return {
        k: getattr(c, k).isoformat() if getattr(c, k) else None for k in ("eta", "etd", "cutoff")
    }


def local(t, c):
    return t.astimezone(ZoneInfo(c.zone))


def place(t, c):
    return cell(local(t, c).strftime("%Y-%m-%d %H:%M %z"), hint=c.zone) if t else ""


def freeze(v):
    return [
        dict(
            seq=c.seq,
            id=c.pk,
            port=c.port,
            terminal=c.terminal,
            berth=c.berth,
            zone=c.zone,
            agent=c.agent.name,
            state=c.state,
            **times(c),
        )
        for c in v.calls.select_related("agent")
    ]


def edition(board, v, action, evidence, **changes):
    revise(v, edition=v.edition + 1, **changes)
    board.add(
        PortChange,
        voyage=v,
        edition=v.edition,
        actor=board.req.member,
        evidence=evidence,
        action=action,
        schedule=freeze(v),
    )


def ports(rows):
    previous = None
    for row in rows:
        ensure(row["eta"] < row["etd"], "每次挂靠离港时间必须晚于到港时间。")
        ensure(not row["cutoff"] or row["cutoff"] <= row["etd"], "截点晚于离港计划。")
        if previous:
            ensure(previous["etd"] < row["eta"], "请按实际时区检查挂靠顺序和航行时间。")
        previous = row
    ensure(len({r["port"] for r in rows}) >= 2, "航次至少需要两个不同港口。")


def create_voyage(board, d, template=None):
    rows = d.pop("calls")
    ports(rows)
    cap = d.pop("capacity") if "capacity" in d else extract(d)
    ensure(
        not Voyage.objects.filter(
            workspace=board.ws, line=d["line"], registry=d["registry"], voyage=d["voyage"]
        ).exists(),
        "该承运人、船舶和航次已经登记。",
    )
    v = board.add(Voyage, "VO", source=d.pop("evidence"), capacity=cap, template=template, **d)
    for n, data in enumerate(rows, 1):
        board.add(PortCall, "PC", voyage=v, seq=n, **data)
    edition(board, v, "create", v.source)
    return v


def prepare_call(c):
    return dict(
        port=c.port, terminal=c.terminal, zone=c.zone, berth=c.berth, agent=c.agent_id, **times(c)
    )


def copy_plan(v, days):
    def move(t, c):
        if not t:
            return None
        try:
            old = local(t, c)
            new = old + timedelta(days=days)
            back = new.astimezone(ZoneInfo("UTC")).astimezone(ZoneInfo(c.zone))
        except (ValueError, OverflowError):
            ensure(False, "复制后日期超出范围。")
        ensure(
            new.year <= 9998 and back.replace(tzinfo=None) == new.replace(tzinfo=None),
            "复制后时间不在当地有效时段，请另选日期。",
        )
        ensure(
            new.replace(fold=0).utcoffset() == new.replace(fold=1).utcoffset(),
            "跨夏令时出现重复时刻，请单独编制航次。",
        )
        return new.isoformat()

    return [
        dict(prepare_call(c), **{k: move(getattr(c, k), c) for k in ("eta", "etd", "cutoff")})
        for c in v.calls.exclude(state="omitted")
    ]


def timetable(v, internal=True, full=False):
    return table(
        "挂港计划与当地时间|Rotation in local time",
        [
            "序号|Seq",
            "港口|Port",
            "码头|Terminal",
            "代理|Agent",
            "截点|Cutoff",
            "到港|Arrival",
            "离港|Departure",
            "状态|State",
        ],
        [
            [
                c.seq,
                link(c, PORTS, "port", c.number) if full else c.port,
                c.terminal,
                external(c.agent, "customers", "name") if internal else c.agent.name,
                place(c.cutoff, c),
                place(c.eta, c),
                place(c.etd, c),
                state(c.state, CALLS),
            ]
            for c in v.calls.select_related("agent")
        ],
    )


def current(v):
    return v.state in ("published", "sailing")


def editable(v):
    return v.state in ("draft", "published", "sailing")


class Rotation(Board):
    slug = ROUTE
    module = "liner"
    model = Voyage
    title = "班轮航次|Liner sailings"
    noun = "航次|Voyage"
    subtitle = "按挂港核查各段舱额与候补缺口|Rotation, segment capacity and waitlists"
    write = LINE_TEAM
    columns = (
        "航次|Voyage",
        "船名|Vessel",
        "航线|Service",
        "承运人|Carrier",
        "委托人|Principal",
        "挂靠顺序|Rotation",
        "首港离港|First departure",
        "状态|State",
    )
    states = SAILINGS
    search = (
        "number",
        "vessel",
        "line",
        "registry",
        "schedule",
        "principal__name",
        "voyage",
        "calls__port",
        "calls__agent__name",
    )
    filters = {
        "customer": ("principal_id", "calls__agent_id", "lots__customer_id", "lots__principal_id"),
        "consol": "lots__booking__consol_id",
        "shipment": "lots__booking__parts__shipment_id",
        "port": "calls__port",
    }
    select = ("principal", "template")
    prefetch = ("calls",)

    def headline(self, v):
        return f"{v.vessel} / {v.voyage} · {v.number}"

    def row(self, v):
        rows = list(v.calls.all())
        return [
            link(v, ROUTE, "voyage", v.number),
            v.vessel,
            v.schedule,
            v.line,
            external(v.principal, "customers", "name"),
            " → ".join(c.port for c in rows if c.state != "omitted"),
            place(rows[0].etd, rows[0]),
            state(v.state, SAILINGS),
        ]

    @command(
        "new",
        "编制航次|New voyage",
        [
            *BASE_FIELDS,
            *dimensions(),
            OVER,
            SEQUENCE,
            proof("运力与委托依据|Appointment and capacity evidence"),
        ],
        create=True,
        style="primary",
        help="录入承运人授权的商业舱额。各航段可另设限额，零表示无可用量。请逐站核对当地时区及时间偏移。|Commercial limits supplied by the carrier. Zero means no availability. Verify each time zone and UTC offset.",
    )
    def new(self, v, d):
        return create_voyage(self, d)

    def duplicate_fields(self, v):
        return [
            text("vessel", "船名|Vessel", 100, default=v.vessel),
            code("registry", "船舶登记号|Registration", 32, default=v.registry),
            text("voyage", "新航次号|New voyage", 40),
            count("days", "按当地日期顺延天数|Local days forward", 1, 3650, default=7),
            proof("复用与核对依据|Reuse authority"),
        ]

    @command(
        "repeat",
        "复用班期|Repeat sailing",
        "duplicate_fields",
        when=lambda v: v.state != "cancelled",
        help="保留当地计划时刻和船舶总舱额。新航次处于草稿，需另行确认挂靠、配额、订舱和发布。|Preserves local times and vessel capacity. Review calls, allotments and bookings before publication.",
    )
    def repeat(self, v, d):
        ensure(
            v.principal.active and all(c.agent.active for c in v.calls.select_related("agent")),
            "请先核实委托人与港口代理。",
        )
        rows = copy_plan(v, d.pop("days"))
        ensure(len(rows) >= 2, "可复用的挂靠不足。")
        rows = [
            dict(
                row,
                agent=c.agent,
                **{
                    k: instant(k, k, required=k != "cutoff").validate(self.req, v, row[k])
                    for k in ("eta", "etd", "cutoff")
                },
            )
            for row, c in zip(
                rows, v.calls.exclude(state="omitted").select_related("agent"), strict=True
            )
        ]
        return create_voyage(
            self,
            dict(
                d,
                principal=v.principal,
                line=v.line,
                schedule=v.schedule,
                calls=rows,
                capacity=v.capacity,
                overbook=v.overbook,
            ),
            v,
        )

    def amend_fields(self, v):
        return [
            lines(
                "calls",
                "现有港序|Rotation",
                PORT_INPUT,
                lo=2,
                hi=60,
                default=[prepare_call(c) for c in v.calls.all()],
            ),
            proof("变更依据|Change authority"),
        ]

    @command(
        "amend",
        "调整挂港计划|Revise rotation",
        "amend_fields",
        when=editable,
        roles=LEADS,
        help="发布后按同一港序调整，变更保留历史版本。已到港的作业请在挂靠记录中处理。|After publishing preserve port order. Record actual events in port calls.",
    )
    def amend(self, v, d):
        rows = d["calls"]
        ports(rows)
        calls = list(v.calls.all())
        locked = v.state != "draft" or v.limits.filter(retired="").exists()
        if locked:
            ensure(
                len(calls) == len(rows)
                and all(c.port == x["port"] for c, x in zip(calls, rows, strict=True)),
                "已发布或已有分配限额，请保留原港序。",
            )
        for i, c in enumerate(calls):
            if i >= len(rows):
                # An already recorded call always keeps its identity and evidence.
                ensure(False, "请保留现有挂港数量，或另编新航次。")
            x = rows[i]
            if c.state != "planned":
                ensure(all(x[k] == getattr(c, k) for k in x), "不可改写已作业或跳港的挂靠。")
            elif any(x[k] != getattr(c, k) for k in x):
                revise(c, **x)
        for i, x in enumerate(rows[len(calls) :], len(calls) + 1):
            self.add(PortCall, "PC", voyage=v, seq=i, **x)
        edition(self, v, "amend", d["evidence"])
        from .space import notify_change

        notify_change(self, v, d["evidence"])

    @command(
        "publish",
        "发布班期|Publish sailing",
        [proof("批准依据|Authority")],
        roles=LEADS,
        when=lambda v: v.state == "draft",
        style="primary",
        help="将航次在公司内开放接单，生成可核对班期。外部发送需另行确认。|Opens bookings inside this company and prepares the schedule for sharing.",
    )
    def publish(self, v, d):
        ensure(
            v.principal.active and all(c.agent.active for c in v.calls.select_related("agent")),
            "请核对有效委托人和代理。",
        )
        edition(
            self,
            v,
            "publish",
            d["evidence"],
            state="published",
            published_at=timezone.now(),
            publication=d["evidence"],
        )

    @command(
        "cancel",
        "取消航次|Cancel sailing",
        [proof("撤班凭据|Cancellation")],
        when=lambda v: v.state in ("draft", "published"),
        roles=LEADS,
        style="danger",
    )
    def cancel(self, v, d):
        ensure(not v.accounts.exclude(state="void").exists(), "请先核实关联船代收支。")
        ensure(not v.lots.filter(state__in=ACTIVE).exists(), "请先改配或撤回全部在途申请。")
        ensure(not v.calls.exclude(state="planned").exists(), "航次已有实际挂靠记录。")
        edition(self, v, "cancel", d["evidence"], state="cancelled")

    def rule_inputs(self, v):
        points = {str(c.seq): f"{c.seq} · {c.port} · {c.terminal}" for c in v.calls.all()}
        return [
            text("title", "分配名称|Plan name"),
            choice("first", "首段起点|From call", points),
            choice("last", "止于挂港|Through call", points),
            ref("principal", "限定委托方|Principal", PARTIES, False),
            ref("customer", "限定客户|Customer", PARTIES, False),
            country("country", "限定装货国|Load country", required=False),
            location("port", "限定装货港|Load port", required=False),
            choice("kind", "限定货型|Cargo class", KINDS, required=False),
            *dimensions(True),
            proof("额度授权|Allocation evidence"),
        ]

    @command(
        "limit",
        "增加分段限额|Add limit",
        "rule_inputs",
        when=editable,
        roles=LEADS,
        help="每个匹配航段单独套用限额。留空不限制，零表示不可用，多个条件同时满足才适用。|Limits apply on each matching leg. Leave blank for no cap. Zero blocks use. Scope conditions must all match.",
    )
    def limit(self, v, d):
        ensure(int(d["first"]) < int(d["last"]), "请按挂港先后限定航段。")
        ensure(not v.limits.filter(title=d["title"], retired="").exists(), "该限额名称已在使用。")
        ensure(
            not d["country"] or not d["port"] or d["port"][:2] == d["country"],
            "请核对限定装货港和国家。",
        )
        if d["port"] or d["country"]:
            ensure(
                v.calls.filter(
                    seq__lt=int(d["last"]), port__startswith=d["port"] or d["country"]
                ).exists(),
                "适用区间内没有符合条件的装货港。",
            )
        bounds = extract(d)
        self.add(SlotRule, voyage=v, bounds=bounds, **d)
        Capacity(v).verify()

    def active_rules(self, v):
        return [
            choice("rule", "分段限额|Limit", {x.pk: x.title for x in v.limits.filter(retired="")}),
            proof("撤销依据|Withdrawal authority"),
        ]

    @command(
        "retire",
        "撤销限额|Retire limit",
        "active_rules",
        when=lambda v: editable(v) and v.limits.filter(retired="").exists(),
        roles=LEADS,
        style="danger",
    )
    def retire(self, v, d):
        revise(v.limits.get(pk=d["rule"], retired=""), retired=d["evidence"])

    def downloads(self, v):
        if v.published_at and v.state != "cancelled":
            return {"schedule": ("班期数据|Schedule", f"{v.number}-v{v.edition}.json")}
        return {}

    def download(self, v, key):
        from rest_framework.renderers import JSONRenderer

        body = dict(
            line=v.line,
            vessel=v.vessel,
            schedule=v.schedule,
            registry=v.registry,
            voyage=v.voyage,
            edition=v.edition,
            calls=[{k: y for k, y in x.items() if k not in ("id", "agent")} for x in freeze(v)],
        )
        return JSONRenderer().render(body), "application/json"
