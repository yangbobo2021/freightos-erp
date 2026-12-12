# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ..access import LEADS
from ..boards.base import command, group, link, note, page, register, stamp, state, table
from ..boards.forms import Lookup, choice, code, count, day, instant, lines, proof, ref, text
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from ..models import Membership, Role
from . import common as c
from . import count_plan as plan
from . import counts
from .models import CountBook, CountEntry

COUNTERS = (*c.STORE, Role.COUNTER)
WORKER = ref(
    "worker",
    "盘点员|Assigned counter",
    Lookup(
        Membership,
        ("user__username", "user__first_name"),
        lambda x: f"{x.user.username} · {x.get_role_display()}",
        lambda q, req, obj: q.filter(role__in=COUNTERS, active=True).select_related("user"),
    ),
)
ENTRY = Lookup(
    CountEntry,
    (
        "position__bin__code",
        "position__number",
        "position__lot__product__sku",
        "position__lot__serial",
    ),
    lambda x: f"{x.position.bin.code} · {x.position.lot.product.sku} · {x.position.number}",
    lambda q, req, r: q.filter(book=r).select_related("position__bin", "position__lot__product"),
)
SCOPE = [
    ref("contract", "仓储协议|Storage agreement", c.CONTRACTS),
    code("zone", "限定库区|Zone only", 60, False),
    ref("bin", "指定货位|Single bin", c.bins(*c.PICKABLE), False),
    count("interval", "目标间隔天数|Target days", 1, 3650, default=30),
    count("limit", "最多货位|Bin limit", 1, 100, default=8),
]


def summary(entry):
    p = entry.position
    return dict(id=entry.pk, bin=p.bin.code, number=p.number, sku=p.lot.product.sku)


@register
class Books(c.StockBoard):
    model = CountBook
    slug = plan.SLUG
    title = "循环盘点|Cycle counts"
    subtitle = (
        "分派盲盘任务并独立核实差异。|Verify physical quantities with independent blind counts."
    )
    noun = "盘点单|Cycle count"
    read = (*COUNTERS, Role.AUDITOR)
    write = LEADS
    states = {
        "open": "待清点|Counting",
        "recount": "需复盘|Recount needed",
        "review": "待核准|Review",
        "done": "已核准|Approved",
        "void": "已撤销|Cancelled",
    }
    select = (
        "contract__owner",
        "contract__warehouse",
        "worker__user",
        "reviewer__user",
        "notice",
        "event",
    )
    search = ("number", "contract__warehouse__code", "slots__bin__code")
    columns = ["盘点单|Count", "仓库|Warehouse", "执行人|Counter", "到期日|Due", "状态|Status"]
    order = ("due", "-id")

    def query(self):
        q = super().query()
        if self.req.member.role == Role.COUNTER:
            return q.filter(worker=self.req.member)
        return q

    def visible(self, r):
        return [
            x
            for x in super().visible(r)
            if x["code"] != "tally" or r.worker_id == self.req.member.pk
        ]

    def row(self, r):
        return [
            link(r, self.slug),
            r.contract.warehouse.code,
            r.worker.user.username,
            r.due,
            state(r.state, self.states),
        ]

    def display(self, r):
        data = list(counts.entries(r))
        meta = group(
            "任务|Assignment",
            [
                ("仓库|Warehouse", r.contract.warehouse.code),
                ("执行人|Assigned", r.worker.user.username),
                ("截止日|Due", r.due),
            ],
        )
        blind = table(
            "清点范围|Locations",
            [
                "货位|Bin",
                "库存号|Stock",
                "SKU",
                "品名|Product",
                "单位|Unit",
                "批号|Batch",
                "序号|Serial",
                "托盘|Plate",
            ],
            [
                [
                    x.position.bin.code,
                    x.position.number,
                    x.position.lot.product.sku,
                    x.position.lot.product.name,
                    x.position.lot.product.uom,
                    x.position.lot.batch,
                    x.position.lot.serial,
                    x.position.plate,
                ]
                for x in data
            ],
        )
        info = dict(state=r.state, entries=[summary(row) for row in data])
        if self.req.member.role not in (*LEADS, Role.AUDITOR) or (
            r.worker == self.req.member and r.state == "open"
        ):
            return page(meta, blind, extra=info)
        rounds = list(r.rounds.select_related("operator__user").order_by("-seq"))
        last = rounds[0] if rounds else None
        current = {v["entry"]: Decimal(v["quantity"]) for v in last.values} if last else {}
        checks = table(
            "差异核对|Reconciliation",
            [
                "货位|Bin",
                "库存|Stock",
                "SKU",
                "账面|Expected",
                "实盘|Observed",
                "差异|Variance",
                "核准|Posted",
            ],
            [
                [
                    x.position.bin.code,
                    c.stock(x.position),
                    x.position.lot.product.sku,
                    num(x.expected),
                    num(current.get(x.pk)),
                    num(current[x.pk] - x.expected) if last else "",
                    num(x.actual),
                ]
                for x in data
            ],
        )
        findings = table(
            "账外发现|Unlisted",
            ["轮次|Round", "货位|Bin", "标识|Tag", "SKU", "批号|Batch", "数量|Quantity"],
            [
                [v.seq, x["bin"], x["tag"], x["sku"], x["batch"], x["quantity"]]
                for v in rounds
                for x in v.found
            ],
        )
        history = table(
            "逐轮实绩|Submissions",
            [
                "轮次|Round",
                "操作员|Operator",
                "时间|Time",
                "货位|Bin",
                "实扫|Scan",
                "数量|Count",
                "备注|Note",
                "依据|Evidence",
            ],
            [
                [
                    v.seq,
                    v.operator.user.username,
                    stamp(v.at),
                    x["bin"],
                    x["scan"],
                    x["quantity"],
                    x["note"],
                    v.evidence,
                ]
                for v in rounds
                for x in v.values
            ],
        )
        decision = group(
            "审批与依据|Disposition",
            [
                ("盘点依据|Scope", r.evidence),
                ("复核人|Approved by", r.reviewer.user.username if r.reviewer else ""),
                ("核准时间|Reviewed", stamp(r.reviewed)),
                ("核准依据|Review", r.review),
                ("差异原因|Reason", r.scores.get("reason", "")),
                ("调整流水|Adjustment", link(r.event, c.EVENTS) if r.event_id else ""),
                ("账外收货核验|Unlisted intake", link(r.notice, "inbound") if r.notice_id else ""),
            ],
        )
        return page(
            meta,
            checks,
            blind,
            history,
            findings,
            decision,
            plan.evidence(r.scores),
            extra=dict(
                **info, scores=r.scores, notice=r.notice_id, event=r.event_id, rounds=len(rounds)
            ),
            notes=[
                note(
                    "请指派另一人独立清点，连续两轮一致后再复核。|Assign a different counter. Two consecutive matching submissions required.",
                    "warning",
                )
            ]
            if r.state == "recount"
            else [],
        )

    @command("plan", "推荐盘点范围|Prioritize counts", SCOPE, create=True, preview=True, style="ai")
    def recommend(self, r, d):
        return plan.recommend(d)

    @command(
        "new",
        "发起盘点|Open count",
        [
            *SCOPE,
            text("snapshot", "方案版本|Digest", 64, readonly=True),
            WORKER,
            day("due", "截止日|Due"),
            proof(),
        ],
        create=True,
    )
    def new(self, r, d):
        book = plan.start(self, d)
        counts.tasks(self, book)
        return book

    def tally_fields(self, r):
        return [
            instant("at", "清点时间，留空用提交时间|Time, defaults to submission", False),
            lines(
                "items",
                "盘点行|Counts",
                [
                    ref("entry", "盘点库存|Stock reference", ENTRY),
                    code("bin", "货位实扫|Scan bin", 60, scanner=True),
                    text("plate", "托盘实扫|Plate scan", 80, False, scanner=True),
                    text(
                        "scan",
                        "库存号、货号或序列号|Stock, SKU or serial scan",
                        250,
                        False,
                        scanner=True,
                    ),
                    qty("quantity", "实盘数|Counted", 0),
                    text("note", "备注（零库存必填）|Note required for zero", 300, False),
                ],
                default=[dict(entry=x.pk) for x in counts.entries(r)],
                hi=300,
            ),
            lines(
                "found",
                "另发现的账外实物|Unlisted goods",
                [
                    code("bin", "发现位置|Bin", 60),
                    text("tag", "实物标识|Tag", 100),
                    code("sku", "SKU", 80),
                    text("batch", "批号|Batch", 100, False),
                    qty(),
                ],
                lo=0,
            ),
            proof(),
        ]

    @command(
        "tally",
        "提交实盘|Submit count",
        "tally_fields",
        roles=COUNTERS,
        when=lambda r: r.state == "open",
        style="primary",
    )
    def tally(self, r, d):
        counts.tally(self, r, d)

    @command(
        "assign",
        "分派清点|Assign counter",
        [WORKER, proof()],
        when=lambda r: r.state in ("open", "recount"),
    )
    def assign(self, r, d):
        counts.assign(self, r, d)

    @command(
        "review",
        "盘点核准|Approve count",
        [
            choice(
                "decision",
                "意见|Decision",
                {"approve": "核准并过账|Approve and post", "recount": "再盘|Recount"},
            ),
            text("reason", "差异查明原因|Variance cause", 300, False),
            proof(),
        ],
        when=lambda r: r.state == "review",
        style="primary",
    )
    def review(self, r, d):
        counts.approve(self, r, d)

    @command(
        "void",
        "撤销盘点|Cancel count",
        [proof()],
        when=lambda r: r.state not in ("done", "void"),
        style="danger",
    )
    def void(self, r, d):
        counts.cancel(self, r, d)
