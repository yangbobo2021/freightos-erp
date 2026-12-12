# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, revise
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
from ..boards.duties import resolve_action
from ..boards.forms import Lookup, choice, count, instant, lines, pair, proof, ref, text
from ..boards.freight import CATEGORIES, PARTIES, digest, ensure
from ..movement import CONTAINERS
from ..sea.models import Booking
from . import space, tally
from .capacity import (
    KINDS,
    LOT_STATES,
    LOTS,
    MEASURES,
    METHODS,
    ORDER,
    QUEUED,
    ROUTE,
    Capacity,
    dimensions,
    profile,
)
from .models import SpaceRequest
from .schedule import LINE_TEAM, SHIPMENTS, Rotation, current, place, timetable

LINKED = Lookup(
    Booking,
    ("number", "carrier_ref", "consol__mbl"),
    lambda b: f"{b.number} · {b.carrier_ref} · {b.consol.mbl}",
    lambda q, req, v: q.filter(
        state="confirmed", consol__vessel=v.vessel, consol__voyage=v.voyage, consol__carrier=v.line
    ).select_related("consol"),
)
MEMO = "舱位授权与委托依据|Booking authority"
BUSY = ("accepted", *QUEUED)
ACTIONS = {
    "request": "申请|Request",
    "accept": "确认|Accepted",
    "standby": "超订|Standby",
    "schedule": "船期调整|Schedule",
    "verified": "确认变更|Reconfirmed",
    "void": "撤销|Cancelled",
    "declined": "拒绝|Declined",
    "rolled": "改船|Rolled",
    "mark": "货物标识|Identification",
    "load": "装船|Loaded",
    "unload": "卸船|Discharged",
    "delivery": "交接|Delivered",
}


def route_cols(cap):
    return table(
        "各航段余量|Uncommitted by leg",
        ["航段|Leg", "区间|Ports", *MEASURES.values()],
        [
            [
                c.seq,
                c.port + " → " + cap.calls[c.seq].port,
                *[str(cap.bounds[c.seq, 0, k] - cap.used[c.seq, 0, k]) for k in MEASURES],
            ]
            for c in cap.calls[:-1]
        ],
    )


def shortage(cap, xs):
    return table(
        "舱额缺口|Constraints",
        [
            "航段|Leg",
            "额度|Limit",
            "维度|Resource",
            "申请|Requested",
            "可用|Available",
            "差额|Short",
        ],
        [
            [
                r["seq"],
                label(cap.names.get(r["band"], "历史限额|Retired limit")),
                label(MEASURES[r["key"]]),
                r["need"],
                r["left"],
                r["gap"],
            ]
            for r in xs
        ],
    )


def allocations(v):
    return table(
        "分段分配上限|Commercial limits",
        [
            "名称|Limit",
            "挂港范围|Rotation",
            "装货范围|Origins",
            "委托人|Principal",
            "客户|Customer",
            "货型|Class",
            *MEASURES.values(),
            "分配依据|Authority",
            "撤销依据|Withdrawal",
        ],
        [
            [
                r.title,
                f"{r.first} → {r.last}",
                r.port or r.country or "*",
                r.principal.name if r.principal_id else "*",
                r.customer.name if r.customer_id else "*",
                label(KINDS[r.kind]) if r.kind else "*",
                *[r.bounds.get(k, "*") for k in MEASURES],
                r.evidence,
                r.retired,
            ]
            for r in v.limits.select_related("principal", "customer").order_by("pk")
        ],
    )


def occupied(model):
    return table(
        "各项额度占用|Commitments by limit",
        [
            "航段|Leg",
            "额度|Limit",
            "维度|Resource",
            "上限|Limit",
            "接单|Accepted",
            "有条件超订|Standby",
            "未接单量|Uncommitted",
            "含超订可申请|Sales headroom",
        ],
        [
            [
                x["seq"],
                label(model.names[x["band"]]),
                label(MEASURES[x["key"]]),
                x["cap"],
                x["accepted"],
                x["standby"],
                x["free"],
                x["allowance"],
            ]
            for x in model.snapshot()
            if x["cap"] != "0" or x["band"]
        ],
    )


def roster(lots, title="舱位申请|Bookings"):
    return table(
        title,
        [
            "申请|Request",
            "装卸港|Lane",
            "委托方|Principal",
            "客户|Customer",
            "优先级|Service",
            "货型|Class",
            "数量|Units",
            *MEASURES.values(),
            "确认号|Reference",
            "状态|State",
            "复核|Check",
        ],
        [
            [
                link(r, LOTS, "number", r.source),
                space.path(r),
                r.principal.name,
                r.customer.name,
                label(ORDER[str(r.priority)]),
                label(KINDS[r.kind]),
                r.quantity,
                *[r.demand[k] for k in MEASURES],
                r.reference,
                state(r.state, LOT_STATES),
                label("待复核|Recheck") if r.recheck else "",
            ]
            for r in lots
        ],
    )


def call_form(v):
    stations = {
        str(c.pk): f"{c.seq} · {c.port} · {c.terminal}"
        for c in v.calls.exclude(state__in=("sailed", "omitted"))
    }
    return [
        choice("origin", "装货挂港|Load call", stations),
        choice("destination", "卸货挂港|Discharge call", stations),
    ]


def stations(v, d):
    calls = {c.pk: c for c in v.calls.all()}
    for key in ("origin", "destination"):
        d[key] = calls[int(d[key])]
    return d


def choose_ports(v):
    return {str(c.seq): c for c in v.calls.all()}


@register
class Sailings(Rotation):
    def display(self, v):
        cap = Capacity(v)
        public = []
        if self.downloads(v):
            public.append(
                dict(
                    title=pair("班期表|Schedule"),
                    code=v.voyage,
                    sections=[
                        group(
                            "航线|Service",
                            [
                                ("承运人|Line", v.line),
                                ("船名|Vessel", v.vessel),
                                ("航线|Service", v.schedule),
                                ("版本|Edition", v.edition),
                            ],
                        ),
                        timetable(v, False),
                    ],
                    footer=pair(
                        "以最新发布的计划和承运回执为准。|Subject to updates and carrier confirmation."
                    ),
                )
            )
        return page(
            group(
                "委托与运力|Appointment",
                [
                    ("承运人|Carrier", v.line),
                    ("委托人|Principal", external(v.principal, "customers", "name")),
                    ("船舶登记号|Registration", v.registry),
                    ("航线|Service", v.schedule),
                    ("委托依据|Authority", v.source),
                    ("首次发布|Publication", stamp(v.published_at)),
                    ("批准|Approval", v.publication),
                    ("来源航次|Template", link(v.template, ROUTE) if v.template_id else ""),
                    ("允许有条件超订|Standby", f"{v.overbook}%"),
                    *[(name, v.capacity[k]) for k, name in MEASURES.items()],
                ],
            ),
            timetable(v, full=True),
            route_cols(cap),
            roster(cap.queue, "候补与有条件超订|Queue") if cap.queue else None,
            roster(cap.accepted, "接单与运输|Confirmed") if cap.accepted else None,
            allocations(v) if v.limits.exists() else None,
            occupied(cap),
            table(
                "班期修订|Schedule revisions",
                [
                    "版次|Edition",
                    "登记日|Recorded",
                    "经办|By",
                    "依据|Evidence",
                    "挂靠与离港时间|Departures",
                ],
                [
                    [
                        x.edition,
                        stamp(x.created_at),
                        x.actor.user.username,
                        x.evidence,
                        " · ".join(f"{r['port']} {r['etd']}" for r in x.schedule),
                    ]
                    for x in v.changes.select_related("actor__user")
                ],
            ),
            metrics=[
                ("挂靠|Calls", len(cap.calls)),
                ("已接单|Accepted", len(cap.accepted)),
                ("候补及超订|Queued", len(cap.queue)),
                ("班期版本|Edition", v.edition),
            ],
            prints=public,
            extra=dict(
                state=v.state,
                calls=[c.pk for c in cap.calls],
                limits=cap.snapshot(),
                queue=[r.pk for r in cap.queue],
                committed=[r.pk for r in cap.accepted],
                edition=v.edition,
            ),
        )

    def booking_inputs(self, v):
        return [
            text("source", "委托参考号|Request reference"),
            ref("principal", "舱额委托方|Space principal", PARTIES, default=v.principal_id),
            ref("customer", "订舱客户|Booking customer", PARTIES),
            ref("booking", "关联货代订舱|Forwarder booking", LINKED, False),
            *call_form(v),
            instant("ready", "就绪时间|Ready"),
            choice("priority", "优先级|Service", ORDER, default="2"),
            choice("kind", "装载类型|Load type", KINDS),
            choice(
                "equipment", "箱货箱型|Container type", {k: k for k in CONTAINERS}, required=False
            ),
            count("quantity", "单元或批次数|Units or lots", 1, 1000000),
            choice("category", "货类|Commodity", CATEGORIES, default="general"),
            text("goods", "品名|Goods", 200),
            *dimensions(),
            text("special", "特殊要求及核实依据|Special authority", 300, False),
            proof(MEMO),
        ]

    @command(
        "request",
        "登记舱位申请|Request space",
        "booking_inputs",
        when=current,
        style="primary",
        help="录入整份委托总占用。标准箱按承运人换算规则填写。申请进入候补队列，确认后才占用正式舱额。|Enter totals across the request. Use the carrier TEU rules. Only accepted requests consume firm space.",
    )
    def request(self, v, d):
        profile(d)
        stations(v, d)
        d["priority"] = int(d["priority"])
        return LOTS, space.request(self, v, d)

    @command(
        "recommend",
        "比选候补组合|Optimize waitlist",
        [choice("method", "接单目标|Objective", METHODS, default="service")],
        when=current,
        style="ai",
        preview=True,
    )
    def recommend(self, v, d):
        plans, token, exact, blocked = space.queue(v, d["method"])
        opts = []
        for i, plan in enumerate(plans):
            ids = sorted(x.pk for x in plan)
            items = [
                dict(lot=str(r.pk), reference=r.booking.carrier_ref if r.booking_id else "")
                for r in plan
            ]
            title = [
                f"方案 {i + 1} · 可接 {len(plan)} 份",
                f"Option {i + 1} · {len(plan)} bookings",
            ]
            opts.append(
                option(
                    title,
                    METHODS[d["method"]],
                    dict(items=items, method=d["method"], snapshot=digest(token, ids)),
                    [roster(plan)],
                    "全部组合比选|Exhaustive" if exact else "按多种顺序试排|Heuristic",
                )
            )
        if blocked:
            opts.append(
                option(
                    "需补正|Review required",
                    "就绪时间、关联单据或挂靠状态需复核。|Check readiness, links or port status.",
                    {},
                    [roster(blocked)],
                )
            )
        for item in opts[: len(plans)]:
            item["target"] = "allocate"
        return suggestions(
            "",
            opts,
            "先检查沿途所有限制，再按目标排序。未获授权的超订不参与正式接单。|All segments and sales limits apply. Offers require confirmed space."
            if plans
            else "当前没有足额候补组合，请核对舱额和交接条件。|No eligible combinations fit the current limits.",
        )

    def approval_fields(self, v):
        return [
            text("snapshot", "舱额版本|Version", 64, readonly=True),
            text("method", "目标|Goal", 32, readonly=True),
            lines(
                "items",
                "逐份确认|Confirm requests",
                [
                    choice(
                        "lot",
                        "申请|Request",
                        {
                            r.pk: r.number + " · " + r.source
                            for r in v.lots.filter(state__in=QUEUED)
                        },
                    ),
                    text("reference", "承运确认号|Booking reference", 80),
                ],
            ),
            proof("整批接单授权|Authority to confirm"),
        ]

    @command(
        "allocate", "确认接单组合|Confirm space", "approval_fields", when=current, style="hidden"
    )
    def allocate(self, v, d):
        ensure(d["method"] in METHODS, "未知接单目标。")
        space.apply(self, v, d)


@register
class Lots(tally.Handling):
    slug = LOTS
    module = "liner"
    title = "承运订舱|Carrier bookings"
    subtitle = "接单、候补、超订、改船与舱单|Acceptance, standby, rolls and manifests"
    noun = "舱位申请|Space request"
    states = LOT_STATES
    write = LINE_TEAM
    model = SpaceRequest
    select = (
        "voyage",
        "origin",
        "destination",
        "customer",
        "principal",
        "booking__consol",
        "prior",
        "updated_by__user",
    )
    filters = {
        "voyage": "voyage_id",
        "customer": ("customer_id", "principal_id"),
        "booking": "booking_id",
        "consol": "booking__consol_id",
        "shipment": "booking__parts__shipment_id",
        "from": "origin__port",
        "to": "destination__port",
        "kind": "kind",
    }
    search = (
        "number",
        "bill",
        "source",
        "reference",
        "customer__name",
        "principal__name",
        "voyage__vessel",
        "voyage__voyage",
        "origin__port",
        "destination__port",
        "goods",
    )
    columns = (
        "申请|Request",
        "船名|Vessel",
        "航次|Voyage",
        "客户|Customer",
        "装卸港|Route",
        "货型|Type",
        "单元|Units",
        "确认号|Reference",
        "状态|State",
    )

    def row(self, r):
        return [
            link(r, LOTS, "number", r.source),
            r.voyage.vessel,
            link(r.voyage, ROUTE, "voyage"),
            r.customer.name,
            space.path(r),
            label(KINDS[r.kind]),
            r.quantity,
            r.reference,
            state(r.state, LOT_STATES),
        ]

    def display(self, r):
        cap = Capacity(r.voyage, r.pk)
        xs = cap.failures(r) if r.state in QUEUED else []
        notes = []
        if r.recheck:
            notes.append(
                note(
                    "班期已调整，请核对委托、截点和港序。|Schedule changed. Review authority, cutoff and rotation.",
                    "danger",
                )
            )
        if r.state == "standby":
            notes.append(
                note(
                    "超订待转正式舱位，禁止作为装运凭证。|Standby space requires firm confirmation before loading.",
                    "danger",
                )
            )
        prior = link(r.prior, LOTS) if r.prior_id else ""
        after = link(r.successor, LOTS) if hasattr(r, "successor") else ""
        return page(
            group(
                "承运委托|Request",
                [
                    ("航次|Sailing", link(r.voyage, ROUTE, "voyage", r.voyage.vessel)),
                    ("委托号|Reference", r.source),
                    ("委托方|Principal", external(r.principal, "customers", "name")),
                    ("客户|Customer", external(r.customer, "customers", "name")),
                    (
                        "货代订舱|Forwarder",
                        link(r.booking, "ocean-bookings") if r.booking_id else "",
                    ),
                    ("装货港|Loading", r.origin.port),
                    ("卸货港|Discharge", r.destination.port),
                    ("就绪时间|Ready", place(r.ready, r.origin)),
                    ("截点|Cutoff", place(r.origin.cutoff, r.origin)),
                    ("优先级|Priority", label(ORDER[str(r.priority)])),
                    ("承运确认号|Reference", r.reference),
                    ("主单号|Bill", r.bill),
                    ("委托凭据|Evidence", r.evidence),
                    ("最新依据|Authority", r.authority),
                    ("原配|Prior", prior),
                    ("后续改配|Next", after),
                ],
            ),
            group(
                "货物与占用|Cargo",
                [
                    ("装载类型|Load", label(KINDS[r.kind])),
                    ("单元|Equipment", r.equipment),
                    ("单元或批次|Units", r.quantity),
                    ("货类|Category", label(CATEGORIES[r.category])),
                    ("品名|Goods", r.goods),
                    ("特殊要求|Special authority", r.special),
                    *[(v, r.demand[k]) for k, v in MEASURES.items()],
                ],
            ),
            group(
                "货物标识|Cargo IDs", [(tally.IDENT[k["kind"]], k["code"]) for k in r.identifiers]
            )
            if r.identifiers
            else None,
            tally.rows(r) if r.tallies.exists() else None,
            shortage(cap, xs) if xs else None,
            table(
                "承运处理记录|Decision history",
                ["时间|Time", "经办|By", "动作|Action", "状态|State", "依据|Evidence"],
                [
                    [
                        stamp(x.created_at),
                        x.actor.user.username,
                        label(ACTIONS[x.action]),
                        state(x.state, LOT_STATES),
                        x.evidence,
                    ]
                    for x in r.events.select_related("actor__user")
                ],
            ),
            notes=notes,
            extra=dict(
                state=r.state,
                shortage=xs,
                demand=r.demand,
                needs_review=r.recheck,
                identifiers=r.identifiers,
                variance=tally.pending(r).exists(),
            ),
        )

    @command(
        "confirm",
        "确认承运|Accept space",
        [
            text("reference", "承运确认号|Booking reference", 80),
            proof("承运人确认凭证|Confirmation"),
        ],
        when=lambda r: r.state in QUEUED,
        style="primary",
    )
    def confirm(self, r, d):
        space.confirm(self, r, d["reference"], d["evidence"])

    @command(
        "standby",
        "授权有条件超订|Authorize standby",
        [proof("超订授权和风险处理|Standby authority")],
        roles=LEADS,
        when=lambda r: r.state == "wait" and r.voyage.overbook > 0,
    )
    def standby(self, r, d):
        space.verify_request(r)
        cap = Capacity(r.voyage, r.pk)
        ensure(not cap.failures(r, standby=True), "已超出有条件超订限额。")
        revise(
            r, state="standby", authority=d["evidence"], updated_by=self.req.member, recheck=False
        )
        revise(r.voyage)
        space.evidence(self, r, "standby", d["evidence"])
        resolve_action(self.req, space.link(r), space.CHANGES, d["evidence"])

    @command(
        "change",
        "确认新班期|Acknowledge schedule",
        [proof("重新确认依据|Reconfirmation")],
        when=lambda r: r.recheck,
    )
    def ack(self, r, d):
        if r.state != "loaded":
            space.verify_request(r)
        else:
            ensure(r.destination.state != "omitted", "卸货港已变动。")
        revise(r, recheck=False, updated_by=self.req.member)
        space.evidence(self, r, "verified", d["evidence"])
        resolve_action(self.req, space.link(r), space.CHANGES, d["evidence"])

    @command(
        "release",
        "退舱或拒绝|Release or decline",
        [
            choice("action", "处置|Action", {"void": "撤销|Cancel", "declined": "拒绝|Decline"}),
            proof("处置回执|Decision"),
        ],
        when=lambda r: r.state in BUSY,
        style="danger",
    )
    def release(self, r, d):
        ensure(r.state in QUEUED or d["action"] == "void", "已接单只能登记撤销回执。")
        space.release(self, r, d["action"], d["evidence"])

    @command(
        "roll",
        "甩载改船|Roll to sailing",
        [
            ref("voyage", "后续航次|New sailing", SHIPMENTS),
            count("origin", "新装货港序|New loading sequence", 1, 60),
            count("destination", "新卸货港序|New discharge sequence", 2, 60),
            proof("改配批准与回执|Roll authority"),
        ],
        when=lambda r: r.state in BUSY and not r.booking_id,
        roles=LEADS,
        help="释放旧舱位，并在目标航次建立新的候补委托。|Releases the old request and creates a new waitlisted request on the target sailing.",
    )
    def roll(self, r, d):
        v = d["voyage"]
        calls = choose_ports(v)
        a, b = calls.get(str(d["origin"])), calls.get(str(d["destination"]))
        ensure(a and b, "请选择目标航次实际挂靠序号。")
        return space.move(self, r, v, a, b, d["evidence"])
