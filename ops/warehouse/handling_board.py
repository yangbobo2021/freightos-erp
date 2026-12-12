# SPDX-FileCopyrightText: 2026 yangbobo2021
import json

from django.utils import timezone

from ..access import LEADS, revise
from ..boards.base import command, group, label, link, note, page, register, stamp, state, table
from ..boards.forms import Lookup, area, choice, code, count, flag, instant, proof, ref, scan, text
from ..boards.freight import amount_text as num
from ..boards.freight import qty
from ..models import Membership, Role
from . import common as c
from . import epcis
from . import handling as h
from .models import HandlingChannel, HandlingJob

WORKERS = h.WORKERS
READ = (*c.STORE, Role.AUDITOR, Role.HANDLER)
WORKER = ref(
    "worker",
    "现场执行人|Assigned worker",
    Lookup(
        Membership,
        ("user__username", "user__first_name"),
        lambda x: f"{x.user.username} · {x.get_role_display()}",
        lambda q, req, obj: q.filter(active=True, role__in=WORKERS).select_related("user"),
    ),
)
CHANNEL = ref(
    "channel",
    "作业通道|Channel",
    Lookup(
        HandlingChannel,
        ("number", "code", "name", "warehouse__code"),
        lambda x: f"{x.warehouse.code} · {x.code} · {x.name}",
        lambda q, req, obj: q.filter(state="active", warehouse__state="open").select_related(
            "warehouse"
        ),
    ),
)
SCAN = [
    scan("job", "扫描指令号|Scan work ticket", 22),
    scan("source", "扫描原位|Scan source", 60),
    scan("scan", "扫描整托或库存标签|Scan load or stock", 250),
]
CONFIRM = qty("quantity", "核对数量合计|Check total quantity")
LOG = {"exception": "报告异常|Issue raised", **h.OUTCOMES}


@register
class Channels(c.StockBoard):
    slug = h.CHANNELS
    title = "设备和手持通道|Handling channels"
    subtitle = "管理现场任务类型、应答时限和重量上限。|Set job type, acknowledgement window and load limits."
    noun = "作业通道|Handling channel"
    read = (*c.STORE, Role.AUDITOR)
    write = LEADS
    states = {"active": "启用|Active", "paused": "暂停|Paused"}
    model = HandlingChannel
    columns = [
        "通道|Channel",
        "仓库|Warehouse",
        "类型|Type",
        "应答分钟|Ack minutes",
        "最大 kg|Max kg",
        "状态|State",
    ]
    search = ("number", "name", "warehouse__code", "code")
    select = ("warehouse",)

    def row(self, r):
        return [
            link(r, self.slug, "code", r.name),
            c.at_site(r.warehouse),
            label(h.KINDS[r.kind]),
            r.minutes,
            num(r.weight),
            state(r.state, self.states),
        ]

    def display(self, r):
        q = r.jobs.filter(active=True).select_related("worker__user", "source", "target")
        return page(
            group(
                "配置|Settings",
                [
                    ("编号|Code", r.code),
                    ("名称|Name", r.name),
                    ("仓库|Warehouse", c.at_site(r.warehouse)),
                    ("类型|Type", label(h.KINDS[r.kind])),
                    ("应答分钟|Ack minutes", r.minutes),
                    ("重量上限 kg|Max kg", num(r.weight)),
                    ("启用依据|Commissioning", r.evidence),
                    ("变更|Change", r.reason),
                ],
            ),
            table(
                "作业队列|Outstanding jobs",
                Jobs.columns,
                [job_row(x) for x in q.order_by("priority", "due")[:80]],
            ),
            metrics=[
                ("待办|Open", q.count()),
                ("已超时|Overdue", q.filter(due__lt=timezone.now()).count()),
            ],
        )

    @command(
        "new",
        "登记通道|Create channel",
        [
            ref("warehouse", "仓库|Warehouse", c.WAREHOUSES),
            code("code", "通道代码|Channel code", 36),
            text("name", "名称|Name", 100),
            choice("kind", "类型|Type", h.KINDS),
            count("minutes", "应答时限分钟|Acknowledge within minutes", 1, 1440, default=10),
            qty("weight", "单次载重上限 kg|Max per load kg"),
            proof("设备、人员与现场核准依据|Equipment and operating authority"),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return self.add(HandlingChannel, "WCH", **d)

    @command("pause", "暂停派发|Pause dispatch", [proof()], when=lambda r: r.state == "active")
    def pause(self, r, d):
        revise(r, state="paused", reason=d["evidence"])

    @command("resume", "恢复派发|Resume dispatch", [proof()], when=lambda r: r.state == "paused")
    def resume(self, r, d):
        revise(r, state="active", reason=d["evidence"])


def job_row(r):
    return [
        link(r, h.JOBS, hint=r.plate),
        r.source.code + " → " + r.target.code,
        r.worker.user.username,
        r.priority,
        stamp(r.due),
        state(r.state, h.STATES),
    ]


def reports(r):
    return table(
        "通道回执|Reports",
        [
            "次数|Try",
            "消息|Message",
            "设备时间|Device time",
            "状态|Status",
            "源位|From",
            "目标位|To",
            "标识|Label",
            "数量|Units",
            "登记|Recorded by",
            "依据|Evidence",
        ],
        [
            [
                x.attempt.seq,
                x.reference,
                stamp(x.at),
                label(h.MESSAGES[x.status]),
                x.content.get("source"),
                x.content.get("target"),
                x.content.get("label"),
                x.content.get("quantity"),
                x.actor.user.username,
                x.evidence,
            ]
            for a in r.attempts.order_by("seq")
            for x in a.reports.select_related("actor__user").order_by("pk")
        ],
    )


def summary(r, restricted):
    return group(
        "现场核实|Floor check",
        [
            ("仓库|Warehouse", r.channel.warehouse.code),
            ("通道|Channel", r.channel.code),
            ("类型|Type", label(h.KINDS[r.channel.kind])),
            ("原位|From", r.source.code),
            ("目标位|To", r.target.code),
            ("整托|Load", r.plate),
            ("实物合计|Total quantity", num(r.quantity)),
            ("执行人|Worker", r.worker.user.username),
            ("完成期限|Due", stamp(r.due)),
            ("最近状态时间|Last report", stamp(r.last_at)),
            ("原因|Issue", r.reason if not restricted else ""),
            (
                "库存实绩|Stock posting",
                link(r.event, c.EVENTS) if r.event_id and not restricted else "",
            ),
        ],
    )


def content(r, restricted):
    return table(
        "逐批明细|Contents",
        [
            "标签|Stock",
            "SKU",
            "批号|Lot",
            "序列号|Serial",
            "数量|Qty",
            "单位|Unit",
            "到位|Posted to",
        ],
        [
            [
                x.position.number if restricted else c.stock(x.position),
                x.position.lot.product.sku,
                x.position.lot.batch,
                x.position.lot.serial,
                num(x.quantity),
                x.position.lot.product.uom,
                c.stock(x.result) if x.result and not restricted else "",
            ]
            for x in h.items(r)
        ],
    )


def attempts(r):
    return table(
        "派发历史|Dispatch attempts",
        [
            "次数|Try",
            "编号|Command",
            "时间|Issued",
            "应答期限|Ack by",
            "人员|Actor",
            "依据|Evidence",
        ],
        [
            [x.seq, str(x.key), stamp(x.sent), stamp(x.expires), x.author.user.username, x.evidence]
            for x in r.attempts.select_related("author__user").order_by("seq")
        ],
    )


def exceptions(r):
    return table(
        "查验记录|Exception checks",
        ["次数|Try", "处置|Decision", "人员|Actor", "时间|At", "原异常|Issue", "依据|Evidence"],
        [
            [
                x.seq,
                label(LOG[x.outcome]),
                x.actor.user.username,
                stamp(x.created_at),
                x.note,
                x.evidence,
            ]
            for x in r.reviews.select_related("actor__user").order_by("pk")
        ],
    )


@register
class Jobs(c.StockBoard):
    slug = h.JOBS
    title = "搬运指令|Handling jobs"
    subtitle = (
        "核对预留、通道消息与实际到位。|Verify reservations, equipment messages and observed moves."
    )
    noun = "搬运任务|Handling job"
    model = HandlingJob
    states = h.STATES
    select = (
        "channel__warehouse",
        "author__user",
        "worker__user",
        "contract__warehouse",
        "source",
        "target__warehouse",
        "event",
    )
    search = (
        "number",
        "plate",
        "channel__code",
        "source__code",
        "target__code",
        "items__position__number",
        "items__position__lot__product__sku",
        "items__position__lot__serial",
    )
    order = ("-active", "priority", "due", "-pk")
    columns = [
        "指令|Ticket",
        "路线|Path",
        "执行人|Worker",
        "优先|Priority",
        "期限|Due",
        "进度|Status",
    ]
    read = READ

    def query(self):
        q = super().query()
        if self.req.member.role == Role.HANDLER:
            return q.filter(worker=self.req.member)
        return q

    def visible(self, r):
        return [
            x
            for x in super().visible(r)
            if x["code"] not in ("confirm", "problem")
            or r.worker_id == self.req.member.pk
            or (x["code"] == "problem" and self.req.member.role in c.STORE)
        ]

    def row(self, r):
        return job_row(r)

    def display(self, r):
        limited = self.req.member.role == Role.HANDLER
        meta = summary(r, limited)
        rows = content(r, limited)
        notes = []
        if r.active and r.due < timezone.now():
            notes.append(
                note(
                    "已过期，请先核对当前实物。|Overdue. Verify physical position first.", "warning"
                )
            )
        if r.state == "sent" and r.attempts.get(seq=r.attempt).expires < timezone.now():
            notes.append(
                note(
                    "设备尚未应答，请联系现场人员查验。|Acknowledgement overdue. Request an on-site check.",
                    "warning",
                )
            )
        if r.state == "exception":
            notes.append(
                note(
                    "保留预留，等待独立核实。|Reservations retained for independent review.",
                    "warning",
                )
            )
        extra = dict(state=r.state, attempt=r.attempt, quantity=num(r.quantity))
        if not limited:
            extra.update(event=r.event_id)
        return page(
            meta,
            rows,
            *(
                []
                if limited
                else [
                    attempts(r),
                    reports(r),
                    exceptions(r),
                    group(
                        "依据|Evidence",
                        [
                            ("派发人|Assigned by", r.author.user.username),
                            ("指令|Record", r.evidence),
                            ("完成|Checked", r.event.evidence if r.event else ""),
                        ],
                    ),
                ]
            ),
            notes=notes,
            extra=extra,
            prints=[]
            if limited
            else [
                dict(
                    title=["搬运核对单", "Handling ticket"],
                    code=r.number,
                    barcode=r.number,
                    sections=[meta, rows],
                    footer=["只凭现场核实确认到位", "Confirm on physical observation only"],
                )
            ],
        )

    def downloads(self, r):
        options = {}
        if self.req.member.role in c.STORE and r.state in ("sent", "ack"):
            options["command"] = (
                "下载原版搬运指令|Download command",
                r.number + f"-{r.attempt}.json",
            )
        if self.req.member.role != Role.HANDLER and "event_id" in r.verification:
            options["epcis"] = (
                "导出 EPCIS 观察事件|Export EPCIS event",
                r.number + "-epcis.jsonld",
            )
        return options

    def download(self, r, key):
        if key == "command":
            a = r.attempts.get(seq=r.attempt)
            return json.dumps(
                dict(**a.packet, digest=a.digest), ensure_ascii=False, sort_keys=True
            ).encode(), "application/json"
        return json.dumps(epcis.document(r), ensure_ascii=False).encode(), "application/ld+json"

    @command(
        "new",
        "分配搬运任务|Plan movement",
        [
            CHANNEL,
            WORKER,
            ref("position", "源库存|Source stock", c.POSITIONS),
            qty("quantity", "数量（有标签须填整托合计）|Quantity or full labelled load total"),
            ref("target", "目标位|Destination", c.bins(*c.PICKABLE)),
            count("priority", "优先级|Priority", 1, 9, default=5),
            instant("due", "应到时间|Due"),
            proof(),
        ],
        create=True,
        style="primary",
    )
    def new(self, r, d):
        return h.create(self, d)

    @command(
        "issue",
        "生成设备指令|Issue command",
        [proof()],
        when=lambda r: r.state == "queued" and r.channel.kind != "rf",
        style="primary",
    )
    def issue(self, r, d):
        h.issue(self, r, d)

    @command(
        "report",
        "接收设备回执|Register report",
        [area("packet", "原始回执 JSON|Report JSON", 16000, True), proof()],
        when=lambda r: r.state in ("sent", "ack"),
        style="primary",
    )
    def report(self, r, d):
        h.report(self, r, d)

    @command(
        "confirm",
        "扫码确认到位|Verify move",
        [*SCAN, scan("target", "扫描目标位|Scan destination", 60), CONFIRM, proof()],
        roles=WORKERS,
        when=h.can_scan,
        style="primary",
    )
    def confirm(self, r, d):
        h.complete(self, r, d)

    @command(
        "assign",
        "改派现场人员|Reassign worker",
        [WORKER, proof()],
        when=lambda r: r.active and r.state != "exception",
        roles=LEADS,
    )
    def reassign(self, r, d):
        revise(r, worker=d["worker"])
        h.tasks(self, r)

    @command(
        "problem",
        "报告搬运异常|Report issue",
        [flag("timeout", "应答超时|Ack timeout"), proof()],
        roles=WORKERS,
        when=lambda r: r.active and r.state != "exception",
        style="danger",
    )
    def problem(self, r, d):
        h.exception(self, r, d)

    @command(
        "resolve",
        "独立核实现场|Resolve on site",
        [
            choice("outcome", "处置|Decision", h.OUTCOMES),
            *SCAN,
            scan("target", "已移动时扫描目标位|Scan destination only if moved", 60, False),
            CONFIRM,
            proof("设备状态、原位和到位依据|Equipment status and physical checks"),
        ],
        roles=LEADS,
        when=lambda r: r.state == "exception",
    )
    def resolve(self, r, d):
        h.resolve(self, r, d)

    @command(
        "cancel",
        "撤销未派发指令|Cancel before issue",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "queued" and r.channel.kind != "rf",
    )
    def cancel(self, r, d):
        h.release(self, r, d)
