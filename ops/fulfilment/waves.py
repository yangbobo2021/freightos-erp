# SPDX-FileCopyrightText: 2026 yangbobo2021
from ..access import LEADS, revise
from ..boards.base import command, group, label, link, note, page, register, stamp, state, table
from ..boards.forms import Lookup, choice, code, count, instant, lines, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from ..models import Membership
from ..warehouse import common as c
from . import picking as pick
from . import service as f
from . import wave_plan as plan
from .models import Fulfilment, PickScan, PickTask, PickWave

WORKER = Lookup(
    Membership,
    ("user__username", "user__first_name"),
    lambda x: x.user.username,
    lambda q, req, r: q.filter(active=True, role__in=c.STORE).select_related("user"),
)
ORDERS = Lookup(
    Fulfilment,
    ("number", "reference", "recipient"),
    lambda x: f"{x.number} · {x.reference}",
    {"state__in": ("reserved", "waved")},
)
SCANS = Lookup(
    PickScan,
    ("position__plate", "position__number", "position__lot__product__sku"),
    lambda x: f"{x.pk} · {x.position.plate} · {x.position.lot.product.sku} · {num(x.quantity)}",
    lambda q, req, r: q.filter(order=r, reversal=None).select_related("position__lot__product"),
)


def task(state="open"):
    return ref(
        "step",
        "拣选任务|Pick task",
        Lookup(
            PickTask,
            (
                "claim__demand__order__number",
                "claim__position__bin__code",
                "claim__demand__product__sku",
            ),
            lambda x: (
                f"{x.seq} · {x.claim.position.bin.code} · {x.claim.demand.product.sku} · {num(x.quantity - x.picked)}"
            ),
            lambda q, req, r: q.filter(wave=r, state=state).select_related(
                "claim__position__bin", "claim__demand__product"
            ),
        ),
    )


LIMITS = [
    ref("contract", "仓储协议|Storage contract", c.CONTRACTS),
    ref("pack", "包装位|Packing bin", c.bins("pack")),
    ref("order", "限定指令|Only this order", ORDERS, False),
    code("zone", "限定库区|Zone only", 60, False),
    instant("cutoff", "最迟交期|Due by", False),
    qty("weight", "负载上限 kg|Load limit kg", default="300"),
    qty("volume", "体积上限 m³|Cube limit m³", default="4"),
    count("max_orders", "最多指令|Order limit", 1, 200, default=20),
    count("max_picks", "最多任务|Pick limit", 1, 200, default=60),
]


def live(r):
    return r.state not in ("closed", "void")


def open_steps(r):
    return live(r) and r.steps.filter(state="open").exists()


def wave_history(order):
    tasks = PickTask.objects.filter(claim__demand__order=order).select_related(
        "wave", "claim__demand"
    )
    return (
        table(
            "拣货进度|Picks",
            [
                "波次|Wave",
                "出货行|Order line",
                "拣选序|Sequence",
                "任务量|Planned",
                "实拣|Picked",
                "进度|State",
            ],
            [
                [
                    link(t.wave, plan.WAVES),
                    t.claim.demand.line,
                    t.seq,
                    num(t.quantity),
                    num(t.picked),
                    state(t.state, pick.STEP_STATES),
                ]
                for t in tasks
            ],
        )
        if tasks.exists()
        else None
    )


class Reverse(c.StockBoard):
    def return_fields(self, r):
        return [
            instant("at", "回库时间|Returned at"),
            lines(
                "items",
                "回库复核|Return scans",
                [
                    ref("receipt", "拣选记录|Pick scan", SCANS),
                    text("tote", "周转箱|Tote", 80),
                    text("scan", "货物实扫|Item scan", 250, scanner=True),
                    qty(),
                    ref(
                        "target",
                        "回库位|Return bin",
                        c.bins(*c.PICKABLE, warehouse=lambda r: r.contract.warehouse),
                    ),
                    code("bin", "回库位实扫|Scan return bin", 60, scanner=True),
                    c.PLATE,
                ],
                hi=500,
                default=[dict(receipt=s.pk, quantity=num(s.quantity)) for s in pick.scans(r)],
            ),
            proof(),
        ]

    @command(
        "unpick",
        "撤拣回库|Reverse picks",
        "return_fields",
        roles=LEADS,
        when=lambda r: (
            r.state in ("partial", "reserved", "picked", "waved")
            and r.scans.filter(reversal=None).exists()
        ),
        style="danger",
    )
    def reverse(self, r, d):
        pick.reverse(self, r, d)


@register
class Waves(c.StockBoard):
    model = PickWave
    slug = plan.WAVES
    title = "波次拣货|Wave picking"
    noun = "拣货波次|Pick wave"
    subtitle = "按交期、库区、载量和历史异常规划拣选。|Build pick routes by deadline, zone, capacity and past issues."
    states = pick.WAVE_STATES
    select = ("contract__warehouse", "contract__owner", "pack", "worker__user", "planner__user")
    search = (
        "number",
        "contract__warehouse__code",
        "contract__owner__name",
        "steps__claim__demand__order__number",
        "worker__user__username",
        "steps__claim__demand__product__sku",
    )
    filters = {
        "worker": "worker_id",
        "warehouse": "contract__warehouse_id",
        "customer": "contract__owner_id",
        "shipment": "steps__claim__demand__order__shipment_id",
        "order": "steps__claim__demand__order_id",
    }
    columns = [
        "波次|Wave",
        "仓库|Warehouse",
        "货主|Owner",
        "拣选员|Worker",
        "库区|Zone",
        "包装位|Pack bin",
        "指令|Orders",
        "任务|Picks",
        "状态|State",
    ]

    def row(self, r):
        return [
            link(r, self.slug),
            c.at_site(r.contract.warehouse),
            c.owner(r.contract),
            r.worker.user.username,
            r.zone,
            r.pack.code,
            r.plan["orders"],
            len(r.plan["steps"]),
            state(r.state, self.states),
        ]

    def display(self, r):
        steps = list(pick.steps(r))
        scans = list(
            PickScan.objects.filter(step__wave=r)
            .select_related("position__bin", "event__actor__user", "step", "order", "reversal")
            .order_by("pk")
        )
        p = r.plan
        upcoming = next((s for s in steps if s.state == "open"), None)
        notes = []
        if upcoming:
            a = upcoming.claim
            name = f"{upcoming.seq} · {a.position.bin.code} → {r.pack.code} · {a.demand.product.sku} × {num(upcoming.quantity - upcoming.picked)}"
            notes.append(note(["下一步 " + name, "Next " + name]))
        info = group(
            "执行条件|Execution",
            [
                ("仓库|Warehouse", c.at_site(r.contract.warehouse)),
                ("货主|Owner", c.owner(r.contract)),
                ("拣选员|Assigned", r.worker.user.username),
                ("库区|Zone", r.zone),
                ("包装位|Packing", c.at_bin(r.pack)),
                ("策略|Strategy", label(plan.STRATEGIES[r.strategy])),
                ("相对路程|Relative distance", f"{p['before']} → {p['distance']}"),
                ("未入选|Excluded", plan.omitted(p)),
                ("重量 kg|Weight kg", f"{p['weight']} / {num(r.weight)}"),
                ("体积 m³|Volume m³", f"{p['volume']} / {num(r.volume)}"),
                ("下达人|Planner", r.planner.user.username),
                ("依据|Evidence", r.evidence),
            ],
        )
        tour = table(
            "拣选路线|Pick route",
            [
                "序|Seq",
                "出货单|Order",
                "行|Line",
                "SKU",
                "货位|Bin",
                "托盘|Plate",
                "库存|Stock",
                "批次|Lot",
                "数量|Quantity",
                "实拣|Picked",
                "状态|State",
                "异常|Issue",
                "处置|Decision",
                "冻结|Hold",
            ],
            [
                [
                    s.seq,
                    link(s.claim.demand.order, f.OUT),
                    s.claim.demand.line,
                    c.product(s.claim.demand.product),
                    c.at_bin(s.claim.position.bin),
                    s.claim.position.plate,
                    c.stock(s.claim.position),
                    c.lot_label(s.claim.position.lot),
                    num(s.quantity),
                    num(s.picked),
                    state(s.state, pick.STEP_STATES),
                    s.issue,
                    s.decision,
                    link(s.hold, "stock-holds") if s.hold_id else "",
                ]
                for s in steps
            ],
        )
        log = table(
            "扫码记录|Scans",
            [
                "序|Seq",
                "出货单|Order",
                "时间|Time",
                "拣选员|Worker",
                "数量|Quantity",
                "周转箱|Tote",
                "包装位|Pack bin",
                "偏离原因|Deviation",
                "流水|Event",
                "退拣|Reversed",
            ],
            [
                [
                    s.step.seq,
                    link(s.order, f.OUT),
                    stamp(s.event.at),
                    s.event.actor.user.username,
                    num(s.quantity),
                    s.position.plate,
                    c.at_bin(s.position.bin),
                    s.deviation,
                    link(s.event, c.EVENTS),
                    link(s.reversal, c.EVENTS) if s.reversal else "",
                ]
                for s in scans
            ],
        )
        return page(
            info,
            tour,
            log,
            notes=notes,
            prints=[
                dict(
                    title=["拣选清单", "Pick list"],
                    code=r.number,
                    sections=[info, tour],
                    footer=["实物须扫码核实", "Verify physical stock by scan"],
                )
            ],
            extra=dict(
                state=r.state,
                steps=[
                    dict(
                        id=x.pk,
                        state=x.state,
                        order=x.claim.demand.order_id,
                        bin=x.claim.position.bin.code,
                        sku=x.claim.demand.product.sku,
                        quantity=num(x.quantity),
                        picked=num(x.picked),
                    )
                    for x in steps
                ],
                scans=[
                    dict(id=x.pk, quantity=num(x.quantity), reversal=x.reversal_id) for x in scans
                ],
                plan=p,
            ),
        )

    @command(
        "plan", "规划拣选路线|Plan a pick route", LIMITS, create=True, preview=True, style="ai"
    )
    def recommend(self, r, d):
        return plan.compare(d)

    @command(
        "new",
        "下达拣选波次|Release wave",
        [
            *LIMITS,
            choice("strategy", "规划策略|Strategy", plan.STRATEGIES),
            text("snapshot", "方案指纹|Plan digest", 64, readonly=True),
            ref("worker", "拣选员|Picker", WORKER),
            proof(),
        ],
        create=True,
    )
    def new(self, r, d):
        return pick.launch(self, d)

    @command(
        "scan",
        "扫码拣货|Scan pick",
        [
            task(),
            code("bin", "来源货位|From bin", 60, scanner=True),
            text("plate", "来源托盘|From plate", 80, False, scanner=True),
            text("scan", "库存条码|Stock scan", 250, scanner=True),
            qty(),
            text("tote", "周转箱条码|Tote scan", 80),
            code("target", "包装位条码|Packing bin scan", 60, scanner=True),
            instant("at", "实拣时间|Picked at"),
            text("deviation", "跳序原因|Reason for changing sequence", 300, False),
            proof(),
        ],
        when=open_steps,
        style="primary",
    )
    def scan(self, r, d):
        pick.confirm(self, r, d)

    @command(
        "issue",
        "报告异常|Report issue",
        [task(), proof("异常及实物情况|Issue and physical findings")],
        when=open_steps,
    )
    def issue(self, r, d):
        pick.own(self, r)
        revise(d["step"], state="issue", issue=d["evidence"])
        pick.progress(self, r)

    @command(
        "resolve",
        "核实异常|Resolve exception",
        [
            task("issue"),
            choice(
                "decision",
                "复核结果|Decision",
                {"retry": "继续拣选|Resume", "short": "确认短拣并冻结|Confirm short and hold"},
            ),
            proof(),
        ],
        roles=LEADS,
        when=lambda r: r.state == "issue",
    )
    def resolve(self, r, d):
        pick.decide(self, r, d)

    @command(
        "assign",
        "重新指派|Reassign",
        [ref("worker", "接手人|New picker", WORKER), proof()],
        roles=LEADS,
        when=live,
    )
    def assign(self, r, d):
        r.worker = d["worker"]
        pick.progress(self, r)

    @command(
        "void",
        "撤销波次|Void wave",
        [proof()],
        when=lambda r: r.state == "open",
        roles=LEADS,
        style="danger",
    )
    def void(self, r, d):
        pick.cancel(self, r, d)
