# SPDX-FileCopyrightText: 2026 yangbobo2021
import json
from decimal import Decimal

from rest_framework.exceptions import APIException

from ..access import LEADS, Conflict, record_event, revise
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
    route,
    state,
    suggestions,
    table,
)
from ..boards.duties import request_action, resolve_action
from ..boards.forms import Lookup, choice, count, lines, proof, ref, text
from ..boards.freight import canonical_digest, currency, ensure, money
from ..controls.registers import CODES, REVIEW, independent
from ..entries.common import ENTRIES
from ..entries.models import Entry
from ..exchange.boards import FX, sheets
from ..money import formatted
from ..tariff.books import CustomsBoard
from . import calculation, rules
from .models import DutyRun
from .plans import PEOPLE, PLAN, PLANS

RUNS = "valuations"
APPROVED = Lookup(
    Entry,
    ("number", "shipment__number", "authority_ref", "party", "transport"),
    lambda e: f"{e.number} · v{e.revision} · {e.jurisdiction} · {e.shipment.number}",
    lambda q, req, obj: q.filter(state__in=calculation.STAGES).select_related("shipment"),
)
COMPONENTS = [
    text("reference", "费用或估价凭据行号|Cost or valuation reference", 160),
    choice("scope", "处理方式|Treatment", calculation.SCOPES),
    currency(),
    money("amount", "原币金额|Amount"),
    choice("basis", "分配依据|Share by", calculation.BASIS, default="billed"),
    text("invoice", "限定发票号|Restrict to invoice", 100, False),
    count("position", "限定发票行号|Line number", hi=99999999, required=False),
    text("reason", "计入或扣减理由|Basis for treatment", 300),
]
DATA = [
    ref("entry", "已复核申报|Reviewed declaration", APPROVED),
    ref("plan", "适用方案|Applicable schedule", PLAN),
    ref("exchange", "关务汇率|Customs rates", sheets("customs"), False),
    lines("costs", "费用与估价调整|Expenses and adjustments", COMPONENTS, lo=0, hi=200),
]
HEADINGS = {
    "billed": "折算货值|Converted invoice",
    "customs": "完税价格|Customs value",
    "inland": "成本调整|Landed adjustments",
    "tax": "应计税费|Taxes",
    "credit": "可回收|Recoverable",
    "cash": "含税总支出|Gross outlay",
    "landed": "到岸成本|Landed cost",
}
TOTAL_KEYS = list(HEADINGS)
NOTICE = "估算仅供核对。实际税款须按主管机关凭据另行核实。|Estimate for review. Reconcile against the authority's actual assessment."


def cost_table(data):
    return table(
        "估价、费用与适用范围|Valuation, charges and scope",
        [
            "引用|Reference",
            "处理|Treatment",
            "原币|Currency",
            "金额|Amount",
            "折值|Converted",
            "依据|Allocation",
            "发票|Invoice",
            "行号|Line",
            "说明|Reason",
        ],
        [
            [
                x["reference"],
                label(calculation.SCOPES[x["scope"]]),
                x["currency"],
                x["amount"],
                x["converted"],
                label(calculation.BASIS[x["basis"]]),
                x["invoice"],
                x["position"] or "",
                x["reason"],
            ]
            for x in data["adjustments"]
        ],
    )


def totals(data):
    return group(
        ["合计 · " + data["currency"], "Summary · " + data["currency"]],
        [(HEADINGS[k], data["totals"][k]) for k in TOTAL_KEYS],
    )


def components(data):
    return table(
        "逐项计算与证明|Tax calculation and evidence",
        [
            "申报行|Item",
            "税项|Code",
            "类别|Type",
            "按价基础|Value basis",
            "税率 %|Percent",
            "从价额|Ad valorem",
            "计量|Units",
            "从量额|Specific",
            "估算|Expected",
            "可回收|Recoverable",
            "规则行|Rule",
            "依据|Provision",
        ],
        [
            [
                r["seq"],
                x["key"],
                label(rules.KINDS[x["kind"]]),
                x["base"],
                x["percent"],
                x["ad"],
                x["units"],
                x["specific"],
                x["amount"],
                x["recoverable"],
                x["rule"],
                x["basis"],
            ]
            for r in data["items"]
            for x in r["taxes"]
        ],
    )


def item_table(data):
    return table(
        "分票与逐项到岸成本|Landed cost by invoice and item",
        [
            "项|Item",
            "发票|Invoice",
            "行|Line",
            "SKU",
            "税号|Code",
            "原产地|Origin",
            "数量|Quantity",
            "原值|Original",
            "替代估值|Substitution",
            *[HEADINGS[k] for k in TOTAL_KEYS],
            "单位成本|Unit cost",
        ],
        [
            [
                r["seq"],
                r["invoice"],
                r["position"],
                r["sku"],
                r["code"],
                r["origin"],
                r["quantity"] + " " + r["unit"],
                r["original_currency"] + " " + r["original"],
                r["substitute"],
                *[r[k] for k in TOTAL_KEYS],
                r["landed_unit"],
            ]
            for r in data["items"]
        ],
    )


def sections(data):
    return [
        totals(data),
        item_table(data),
        components(data),
        *(
            [
                cost_table(data),
                table(
                    "费用分配|Allocated costs",
                    ["申报行|Item", "调整项|Cost row", "范围|Treatment", "分摊额|Allocated"],
                    [
                        [r["seq"], x["line"], label(calculation.SCOPES[x["scope"]]), x["value"]]
                        for r in data["items"]
                        for x in r["allocations"]
                    ],
                ),
            ]
            if data["adjustments"]
            else []
        ),
    ]


def source(d):
    return calculation.calculate(d["entry"], d["plan"], d.get("exchange"), d["costs"])


def inputs(d):
    return [dict(c, amount=formatted(c["amount"], c["currency"])) for c in d["costs"]]


@register
class Estimates(CustomsBoard):
    model = DutyRun
    slug = RUNS
    states = CODES
    title = "估价与到岸成本|Valuation & landed cost"
    noun = "估算|Estimate"
    subtitle = "以已核定申报和适用规则计算逐行税基、估算金额和单位成本。|Trace item values, tax estimates and unit cost to the approved entry."
    select = ("revision__entry__shipment", "plan", "exchange", "author__user", "reviewer__user")
    read = PEOPLE
    columns = [
        "估算|Estimate",
        "申报|Entry",
        "单票|Shipment",
        "版本|Revision",
        "方案|Scheme",
        "币种|Currency",
        "税费|Tax",
        "到岸成本|Landed",
        "状态|State",
    ]
    filters = {
        "entry": "revision__entry_id",
        "shipment": "revision__entry__shipment_id",
        "customer": "revision__entry__shipment__customer_id",
        "plan": "plan_id",
    }
    search = (
        "number",
        "plan__name",
        "revision__entry__number",
        "revision__entry__shipment__number",
        "revision__entry__party",
        "currency",
    )

    def visible(self, obj):
        return [x for x in super().visible(obj) if x["code"] != "new"]

    def row(self, r):
        e = r.revision.entry
        return [
            link(r, RUNS),
            link(e, ENTRIES),
            external(e.shipment, "shipments"),
            r.revision.revision,
            link(r.plan, PLANS),
            r.currency,
            formatted(r.duty, r.currency),
            formatted(r.total, r.currency),
            state(r.state, CODES),
        ]

    def usable(self, r):
        if r.state not in ("draft", "active"):
            return False
        try:
            calculation.recheck(r)
            return True
        except APIException:
            return False

    def display(self, r):
        data = r.result
        e = r.revision.entry
        notes = [note(NOTICE)]
        current = self.usable(r)
        if not current:
            notes.append(
                note(
                    "保留历史结果。原申报、估算或适用依据已变更，请重新核实。|Historical only. Entry, estimate or underlying terms changed.",
                    "warning",
                )
            )
        elif r.state == "draft" and r.revision.assessments.filter(state="active").exists():
            notes.append(
                note(
                    "当前申报已有在用结果，批准新估算会替换原结果。|Approval will replace the existing estimate.",
                    "warning",
                )
            )
        return page(
            group(
                "计算记录|Calculation record",
                [
                    ("申报|Declaration", link(e, ENTRIES)),
                    ("版本|Revision", data["revision"]),
                    ("适用日期|As of", data["applicable"]),
                    ("税费方案|Schedule", link(r.plan, PLANS, "name")),
                    ("方案版本|Edition", r.plan.edition),
                    ("汇率|FX", link(r.exchange, FX) if r.exchange else ""),
                    ("原始依据|Evidence", r.evidence),
                    ("经办|Prepared", r.author.user.username),
                    ("复核|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                    ("意见|Decision", r.decision),
                    ("终止|Retirement", r.reason),
                    ("SHA-256", r.digest),
                ],
            ),
            *sections(data),
            notes=notes,
            metrics=[
                ("币种|Currency", r.currency),
                ("申报行|Items", len(data["items"])),
                ("税费|Taxes", data["totals"]["tax"]),
                ("到岸成本|Landed", data["totals"]["landed"]),
            ],
            extra=dict(
                state=r.state, current=current, levies=data["levies"], totals=data["totals"]
            ),
        )

    def downloads(self, r):
        return {"estimate": ("下载估算明细|Calculation file", r.number + ".json")}

    def download(self, r, key):
        ensure(canonical_digest(r.result) == r.digest, "请核实计算结果。")
        data = {
            "estimate": r.number,
            "status": r.state,
            "sha256": r.digest,
            "calculation": r.result,
        }
        return json.dumps(
            data, ensure_ascii=False, indent=2, sort_keys=True
        ).encode(), "application/json"

    @command(
        "estimate",
        "逐项估算|Calculate valuation",
        DATA,
        create=True,
        style="primary",
        preview=True,
        help="请核实贸易条款和费用包含范围。按需补充未含运保费、应扣减部分或逐行替代估值。|Check trade terms and inclusions. Enter costs, deductions or approved substitute values as needed.",
    )
    def estimate(self, r, d):
        v, data, digest = source(d)
        values = dict(
            entry=d["entry"].pk,
            plan=d["plan"].pk,
            exchange=d["exchange"].pk if d["exchange"] else None,
            costs=inputs(d),
            snapshot=digest,
        )
        return suggestions(
            "new",
            [
                option(
                    [f"{v.entry.number} · v{v.revision} · {data['currency']}"] * 2,
                    "按行核对计价和税基，确认后生成独立复核任务。|Check item values and tax bases before independent review.",
                    values,
                    sections(data),
                    data["totals"]["landed"],
                )
            ],
            "按核定的申报及汇率试算。未生成外部凭证。|Based on reviewed inputs. No external record has been issued.",
            [note(NOTICE, "warning")],
        )

    @command(
        "new",
        "提交估算|Submit estimate",
        [*DATA, text("snapshot", "计算版本|Calculation", 64, readonly=True), proof()],
        create=True,
    )
    def new(self, r, d):
        v, data, digest = source(d)
        if digest != d["snapshot"]:
            raise Conflict("费用、申报或依据已变，请重新估算。")
        run = self.add(
            DutyRun,
            "DV",
            revision=v,
            plan=d["plan"],
            exchange=d["exchange"],
            author=self.req.member,
            evidence=d["evidence"],
            currency=d["plan"].currency,
            inputs=inputs(d),
            result=data,
            digest=digest,
            duty=Decimal(data["totals"]["tax"]),
            total=Decimal(data["totals"]["landed"]),
        )
        request_action(
            self.req,
            route(RUNS, run.pk),
            "duty-review",
            v.entry.number + " · 到岸成本待核",
            "请核对本版申报的税费及分配依据。",
            shipment=v.entry.shipment,
            due=v.entry.due,
            urgent=False,
        )
        return run

    @command(
        "review",
        "复核到岸成本|Review valuation",
        [choice("decision", "结论|Decision", REVIEW), proof()],
        roles=LEADS,
        when=lambda r: r.state == "draft",
        style="primary",
    )
    def review(self, r, d):
        independent(self, r)
        ok = d["decision"] == "accept"
        if ok:
            calculation.recheck(r)
            for old in r.revision.assessments.filter(state="active"):
                ensure(
                    not old.notices.filter(state__in=("draft", "active", "issued")).exists(),
                    "在用结果已有税单，请先处理更正。",
                )
                ensure(old.pk < r.pk, "请先核对较新的估算。")
                revise(old, state="superseded", reason=r.number)
                record_event(self.req, old, "supersede", replacement=r.number)
        resolve_action(self.req, route(RUNS, r.pk), "duty-review", d["evidence"])
        revise(
            r,
            state="active" if ok else "rejected",
            reviewer=self.req.member,
            decision=d["evidence"],
        )

    @command(
        "retire",
        "撤回估算|Withdraw estimate",
        [proof()],
        roles=LEADS,
        when=lambda r: r.state == "active",
    )
    def retire(self, r, d):
        ensure(
            not r.notices.filter(state__in=("draft", "active", "issued")).exists(),
            "请先处理已关联的税单。",
        )
        revise(r, state="withdrawn", reason=d["evidence"])
