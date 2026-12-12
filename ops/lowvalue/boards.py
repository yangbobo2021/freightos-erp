# SPDX-FileCopyrightText: 2026 yangbobo2021
from collections import Counter

from django.db.models import Count
from django.utils import timezone

from ..access import LEADS
from ..boards.base import (
    cell,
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
from ..boards.forms import Lookup, area, choice, csvfile, day, instant, proof, ref, text
from ..boards.freight import JOBS, amount_text
from ..controls.registers import REVIEW
from ..exchange.boards import FX, sheets
from ..money import formatted
from ..tariff.books import CustomsBoard
from . import service, signals
from .assessment import COLUMNS, FLAGS, REPLIES, SIZE, TREATMENT, assess
from .models import ParcelBatch, ParcelItem, ParcelProgram
from .programs import BATCH, LINES, PROG, WARNING

PROGRAM = Lookup(
    ParcelProgram,
    ("number", "code", "jurisdiction", "edition", "mode"),
    lambda x: f"{x.code} · {x.edition} · {x.channel}",
    {"state": "active"},
)
START = [
    ref("shipment", "运输单票|Shipment", JOBS),
    ref("program", "核定方案|Approved program", PROGRAM),
    day("applicable_on", "申报适用日|Effective day"),
    ref(
        "rates",
        "核定海关汇率（跨币种）|Customs FX for multiple currencies",
        sheets("customs"),
        False,
    ),
]
FILE = csvfile("original", "商品清单 CSV|Item-level manifest", limit=SIZE, hint=COLUMNS)
MESSAGE = [text("identifier", "消息编号|Message ID"), proof("消息依据|Message evidence")]
EVENT = [
    choice(
        "scope",
        "范围|Scope",
        {
            "single": "逐包|Single",
            "bulk": "全部待批量递交|All pending bulk",
            "full": "全部待常规递交|All pending full entry",
        },
        default="single",
    ),
    text("tracking", "追踪号（单包）|Tracking (single parcel)", 80, False),
    choice("action", "动作|Event", service.ACTIONS),
    instant("at", "实际时间|Occurred"),
    text("reference", "外部回执号|External reference"),
    area("note", "逾期、更正、补料说明|Late, corrected or supplemented", 300),
    *MESSAGE,
]


def flags(keys):
    if not keys:
        return ""
    return cell([" / ".join(FLAGS[k].split("|")[i] for k in keys) for i in [0, 1]], tone="held")


def active(r):
    return r.state in service.IN_FLIGHT


def tracking(x):
    return link(x, LINES, "tracking")


def link_list(r, n, extra=""):
    return cell(str(n), f"/work/{LINES}?batch={r.pk}" + extra)


@register
class Batches(CustomsBoard):
    slug = BATCH
    title = "跨境包裹批量申报|Parcel clearance batches"
    noun = "快件批次|Parcel batch"
    subtitle = "合并包裹货项，复核本地资格，分别跟进批量与常规办理回执。|Group parcel items, review exceptions and verify both bulk and full-entry outcomes."
    model = ParcelBatch
    select = (
        "program",
        "shipment__consol",
        "rates",
        "author__user",
        "reviewer__user",
        "verified_by__user",
    )
    search = ("number", "reference", "shipment__number", "filer", "program__code", "office")
    filters = {
        "shipment": "shipment_id",
        "program": "program_id",
        "customer": "shipment__customer_id",
        "consol": "shipment__consol_id",
    }
    states = service.STATES
    columns = [
        "批次|Batch",
        "单票|Shipment",
        "方案|Program",
        "参考号|Reference",
        "包裹|Parcels",
        "合计|Total",
        "截止|Cutoff",
        "状态|Status",
    ]

    def query(self):
        return super().query().defer("original")

    def row(self, r):
        return [
            link(r, BATCH),
            external(r.shipment, "shipments"),
            link(r.program, PROG, "code"),
            r.reference,
            link_list(r, r.parcel_count),
            formatted(r.amount, r.program.currency) + " " + r.program.currency,
            stamp(r.cutoff),
            state(r.state, self.states),
        ]

    def overview(self, q):
        pending = q.exclude(state__in=[*service.CLOSED, "verified"])
        return page(
            notes=[note(WARNING)],
            metrics=[
                ("待办|Pending", pending.count()),
                ("逾期|Late", pending.filter(cutoff__lte=timezone.now()).count()),
                ("异常|Exceptions", pending.filter(state="attention").count()),
            ],
        )

    def display(self, r):
        counts = service.counts(r)
        treatments = dict(
            r.parcels.values("treatment").annotate(n=Count("pk")).values_list("treatment", "n")
        )
        recommended = r.parcels.filter(details__has_key="review").order_by(
            "-details__review__priority", "pk"
        )
        examples = r.parcels.filter(treatment="full").order_by("pk")[:40]
        return page(
            group(
                "汇总|Summary",
                list(zip(self.columns, self.row(r), strict=True))
                + [
                    ("申报日|Effective", r.applicable_on),
                    ("责任方|Filer", r.filer),
                    ("口岸|Office", r.office),
                    ("货项|Items", r.record_count),
                    (
                        "建议优先复核|Suggested checks",
                        link_list(r, recommended.count(), "&priority=1"),
                    ),
                    ("公斤|Gross kg", amount_text(r.gross)),
                    ("汇率|Exchange rates", link(r.rates, FX) if r.rates_id else ""),
                    ("原始 SHA-256|Source SHA-256", r.sha256),
                    ("清单摘要|Decision SHA-256", r.digest),
                    ("经办|Author", r.author.user.username),
                    ("依据|Evidence", r.evidence),
                    ("复核|Reviewer", r.reviewer.user.username if r.reviewer_id else ""),
                    ("决定|Decision", r.decision),
                    ("核放人|Verifier", r.verified_by.user.username if r.verified_by_id else ""),
                    ("核放|Authorized", stamp(r.authorized_at)),
                    ("依据|Permission", r.permission),
                    ("撤销|Withdrawal", r.reason),
                ],
            ),
            signals.panel((tracking(x), x.details) for x in recommended[:60]),
            table(
                "点击数量查看包裹|Open a count to inspect parcels",
                ["状态|State", "包裹数|Parcels"],
                [
                    [state(k, service.ROWS), link_list(r, n, "&state=" + k)]
                    for k, n in counts.items()
                ],
            ),
            table(
                "常规办理 · 前 40 包|First 40 full entries",
                ["追踪号|Tracking", "订单|Order", "金额|Value", "依据|Reason", "说明|Notes"],
                [
                    [
                        tracking(x),
                        x.order,
                        formatted(x.value, r.program.currency),
                        flags(x.flags) or label("报送后转常规|Diverted after filing"),
                        x.adjustment,
                    ]
                    for x in examples
                ],
            ),
            table(
                "消息登记|Messages",
                ["消息|ID", "条数|Rows", "经办|Clerk", "登记时间|Logged", "依据|Proof", "SHA-256"],
                [
                    [
                        m.identifier,
                        m.size,
                        m.actor.user.username,
                        stamp(m.created_at),
                        m.evidence,
                        m.sha256,
                    ]
                    for m in r.messages.select_related("actor__user").defer("original")
                ],
            ),
            table(
                "已核放记录|Release decisions",
                ["经办|By", "许可时间|Authorized from", "核实时间|Verified", "依据|Proof"],
                [[x["actor"], x["authorized"], x["checked"], x["evidence"]] for x in r.checks],
            ),
            metrics=[
                (TREATMENT[k], link_list(r, treatments.get(k, 0), "&treatment=" + k))
                for k in ("bulk", "full")
            ]
            + [("已放行|Released", link_list(r, counts.get("released", 0), "&state=released"))],
            extra=dict(
                state=r.state,
                counts=counts,
                treatments=treatments,
                items=r.record_count,
                parcels=r.parcel_count,
            ),
        )

    def downloads(self, r):
        files = {"source": ("原始文件与回执|Source and responses", r.number + "-archive.json")}
        if active(r):
            for k in r.parcels.order_by().values_list("treatment", flat=True).distinct():
                files[k] = (TREATMENT[k], f"{r.number}-{k}.json")
        return files

    def download(self, r, key):
        return service.exchange(r, key)

    @command(
        "plan",
        "导入并分流|Import and assess",
        [*START, FILE],
        create=True,
        preview=True,
        style="ai",
        help=WARNING,
    )
    def plan(self, r, d):
        core, info, totals, basis = assess(self, d)
        p = d["program"]
        reasons = Counter(k for x in info.values() for k in x["flags"])
        ordered = sorted(info.values(), key=lambda x: not x["flags"])
        sections = [
            group(
                "申报核对|Summary",
                [
                    ("合并金额|Combined", formatted(core["amount"], p.currency) + " " + p.currency),
                    (
                        "件重|Parcels and kg",
                        str(len(info)) + " / " + amount_text(core["gross"]) + " kg",
                    ),
                    ("批量办理|Bulk", totals["bulk"]),
                    ("转常规|Full", totals["full"]),
                ],
            ),
            table(
                "例外原因（可重合）|Overlapping exceptions",
                ["原因|Reason", "包数|Parcels"],
                [[label(FLAGS[k]), n] for k, n in reasons.items()],
            ),
            table(
                "例外优先 · 前 60 包|First 60 parcels, exceptions first",
                [
                    "追踪号|Tracking",
                    "归并金额|Group total",
                    "本包金额|Value",
                    "路径|Route",
                    "复核|Check",
                ],
                [
                    [
                        x["tracking"],
                        x["details"]["group_value"],
                        formatted(x["value"], p.currency),
                        label(TREATMENT[x["treatment"]]),
                        flags(x["flags"]),
                    ]
                    for x in ordered[:60]
                ],
            ),
        ]
        hints = signals.panel(
            (x["tracking"], x["details"])
            for x in sorted(
                info.values(), key=lambda x: -x["details"].get("review", {}).get("priority", 0)
            )
        )
        if hints:
            sections.insert(1, hints)
        values = dict(
            shipment=d["shipment"].pk,
            program=p.pk,
            rates=d["rates"].pk if d["rates"] else None,
            applicable_on=d["applicable_on"],
            original=d["original"],
            basis=basis,
        )
        return suggestions(
            "new",
            [option("按已核定方案分组|Group by approved terms", WARNING, values, sections)],
            "请核对例外和合并口径。保存后可查看全部包裹。|Check aggregation and exceptions. Every parcel is available after saving.",
            notes=[note(signals.POLICY)] if hints else [],
        )

    @command(
        "new",
        "保存申报批次|Save batch",
        [
            *START,
            csvfile("original", "清单|Manifest", SIZE, readonly=True),
            text("basis", "分组依据|Assessment", 64, readonly=True),
            text("reference", "批次参考|Batch reference", 100),
            text("filer", "办理方|Filer", 160),
            text("office", "受理口岸|Office", 80),
            instant("cutoff", "提交截止|Filing deadline"),
            proof(),
        ],
        create=True,
        style="hidden",
    )
    def new(self, r, d):
        return service.create(self, d)

    @command(
        "review",
        "复核批次|Review batch",
        [
            choice("decision", "决定|Decision", REVIEW),
            proof("逐包、授权与监管复核|Parcel checks and authorization"),
        ],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        service.review(self, r, d)

    @command("event", "登记递交或回执|Record event", EVENT, when=active)
    def event(self, r, d):
        service.apply(self, r, dict(d, original=""))

    @command(
        "response",
        "导入逐包回执|Import parcel receipts",
        [csvfile("original", "回执 CSV|Receipts", SIZE, hint=REPLIES), *MESSAGE],
        when=active,
        help="动作可填 sent / filed / registered / query / answered / held / refused / diverted / released。时间须含时区。|Use the documented event codes and include the UTC offset.",
    )
    def response(self, r, d):
        service.apply(self, r, d)

    @command(
        "confirm",
        "核实整批放行|Verify release",
        [instant("authorized_at", "实际允许交付时间|Permitted from"), proof()],
        roles=LEADS,
        when=lambda r: r.state == "received",
        style="primary",
    )
    def confirm(self, r, d):
        service.confirm(self, r, d)

    @command(
        "withdraw",
        "撤销批次|Withdraw",
        [proof("核实外部撤回的凭据|External withdrawal evidence")],
        roles=LEADS,
        when=lambda r: r.state not in service.CLOSED,
    )
    def withdraw(self, r, d):
        service.withdraw(self, r, d)


@register
class Parcels(CustomsBoard):
    slug = LINES
    title = "包裹申报明细|Parcel clearances"
    noun = "包裹|Parcel"
    subtitle = "按追踪号或订单查找逐包资料，查看分流条件与全部回执。|Trace individual parcels, routing decisions and responses."
    model = ParcelItem
    select = ("batch__program", "batch__shipment", "adjusted_by__user")
    states = service.ROWS
    search = ("tracking", "order", "batch__reference", "batch__number", "reference")
    filters = {"batch": "batch_id", "treatment": "treatment", "shipment": "batch__shipment_id"}
    columns = [
        "追踪号|Tracking",
        "批次|Batch",
        "订单|Order",
        "公斤|Gross kg",
        "金额|Value",
        "路径|Treatment",
        "依据|Exceptions",
        "状态|State",
    ]

    def results(self):
        q = super().results()
        if self.req.query_params.get("priority") == "1":
            return q.filter(details__has_key="review").order_by("-details__review__priority", "pk")
        return q

    def headline(self, x):
        return x.tracking

    def row(self, x):
        c = x.batch.program.currency
        return [
            tracking(x),
            link(x.batch, BATCH),
            x.order,
            amount_text(x.gross),
            formatted(x.value, c) + " " + c,
            label(TREATMENT[x.treatment]),
            flags(x.flags),
            state(x.state, self.states),
        ]

    def display(self, x):
        v = x.details
        return page(
            group(
                "包裹资料|Parcel",
                list(zip(self.columns, self.row(x), strict=True))
                + [
                    ("批次状态|Batch status", state(x.batch.state, service.STATES)),
                    ("单票|Shipment", external(x.batch.shipment, "shipments")),
                    ("合并金额|Group total", v["group_value"]),
                    ("卖家|Seller", v["seller"]),
                    ("买家|Buyer", v["buyer"]),
                    ("收件人|Recipient", v["recipient"]),
                    ("地址|Address", v["address"]),
                    ("税务|Tax ref", v["tax_ref"]),
                    ("调整人|Reviewed by", x.adjusted_by.user.username if x.adjusted_by_id else ""),
                    ("调整依据|Reason", x.adjustment),
                    ("外部号|Authority reference", x.reference),
                    ("最新|Latest", stamp(x.last_at)),
                ],
            ),
            signals.panel([(tracking(x), v)]),
            table(
                "货项|Contents",
                [
                    "项号|Item",
                    "品名|Description",
                    "产地|Origin",
                    "归类|HS",
                    "监管|Control",
                    "件数|Units",
                    "公斤|kg",
                    "原币|Value",
                    "折合|Converted",
                ],
                [
                    [
                        a["item"],
                        a["description"],
                        a["origin"],
                        a["hs"],
                        a["control"],
                        a["units"],
                        a["gross"],
                        a["value"] + " " + a["currency"],
                        a["converted"],
                    ]
                    for a in v["items"]
                ],
            ),
            table(
                "回执|History",
                [
                    "消息|Message",
                    "动作|Action",
                    "外部号|Reference",
                    "实际时间|When",
                    "经办|Clerk",
                    "说明|Note",
                    "依据|Evidence",
                ],
                [
                    [
                        e.message.identifier,
                        state(e.kind, self.states),
                        e.reference,
                        stamp(e.at),
                        e.message.actor.user.username,
                        e.explanation,
                        e.message.evidence,
                    ]
                    for e in x.responses.select_related("message__actor__user").defer(
                        "message__original"
                    )
                ],
            ),
            notes=[note(signals.POLICY)] if v.get("review") else [],
            extra=dict(flags=x.flags, treatment=x.treatment, state=x.state, review=v.get("review")),
        )

    @command(
        "divert",
        "整组转常规|Route group to full entry",
        [proof()],
        when=lambda x: x.treatment == "bulk" and x.batch.state == "draft",
        help="同组内的批量候选都会改为常规办理，需由其他主管复核。|All bulk candidates in this group will be routed to full entry for independent review.",
    )
    def divert(self, x, d):
        service.divert(self, x, d)
