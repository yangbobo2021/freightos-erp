# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from ..boards.base import group, label, option, stamp, suggestions, table
from ..boards.forms import Lookup, choice, ref
from ..boards.freight import ensure
from ..money import formatted
from . import haul_facts, intake, routing
from . import hauling as a
from .models import RoadOrder, RoadRun

TARGET = {
    "customer": a.SIDE["customer"],
    "carrier": a.SIDE["carrier"],
    "driver": "主驾结算|Primary driver",
    "partner": "搭班结算|Second driver",
}
RUN = Lookup(
    RoadRun,
    (
        "number",
        "shift__driver__name",
        "shift__power__registration",
        "stops__order__number",
        "stops__order__reference",
    ),
    lambda r: r.number + " · " + r.shift.power.registration,
    lambda q, req, obj: q.exclude(state__in=("void", "declined", "active", "hold")).select_related(
        "shift__fleet",
        "shift__power",
        "origin",
        "destination",
        "shift__driver",
        "shift__partner",
        "shift__rule",
    ),
)
ORDER = Lookup(
    RoadOrder,
    ("number", "reference", "customer__name"),
    lambda r: r.number + " · " + r.reference,
    lambda q, req, obj: q.exclude(state="void").select_related(
        "customer", "loading", "unloading", "shipment"
    ),
)
SCOPE = [
    ref("run", "运行车次|Trip", RUN),
    choice("selection", "计费对象|Scope", TARGET, default="customer"),
    ref("order", "对客委托（合载须选）|Customer order for pooled trip", ORDER, False),
]
HELP = "选择已排车或完成运次。整趟结算无需指定委托。供参考的预排费用尚未采用实绩。|Choose a planned or completed trip. Leave the order empty for whole-trip settlement. Planned costs are estimates only."


def calculate(d):
    run = d["run"]
    target = d["selection"]
    order = d["order"]
    driver = None
    if target == "customer":
        if not order:
            rows = list(
                run.stops.filter(kind="pickup").select_related("order__loading", "order__shipment")[
                    :2
                ]
            )
            ensure(len(rows) == 1, "请指定合载运次的对客委托。")
            order = rows[0].order
    else:
        ensure(not order, "整趟结算请留空委托。")
        if target in ("driver", "partner"):
            driver = getattr(run.shift, target)
            ensure(driver, "未分配指定驾驶人员。")
    card, data, digest = haul_facts.price(run, order, driver)
    return card, order, data, digest


def results(d):
    diff = ""
    if d["baseline"] is not None:
        diff = formatted(Decimal(d["amount"]) - Decimal(d["baseline"]), d["currency"])
    return [
        group(
            "合同套价|Contract match",
            [
                ("运次|Trip", d["run"]),
                ("合同价|Tariff", d["reference"]),
                ("服务日|Service date", d["date"]),
                ("计费对象|Scope", label(a.SIDE[d["side"]])),
                ("委托|Order", d["order"]),
                ("司机|Driver", d["driver"]),
                ("往来方|Account", d["party"]),
                ("合计|Total", d["currency"] + " " + d["amount"]),
                ("原计划按本价|Original plan at these rates", d["baseline"] or ""),
                ("差额|Variance", diff),
                ("核对提示|Review", " · ".join(d["warnings"])),
                ("入账限制|Holds", " · ".join(d["gaps"])),
            ],
        ),
        table(
            "计价明细|Rated services",
            [
                "代码|Code",
                "名称|Fee",
                "计量|Measure",
                "站点|Stop",
                "计量数|Measured",
                "计价档|Units",
                "金额|Amount",
            ],
            [
                [
                    x["code"],
                    x["label"],
                    label(a.MEASURES[x["basis"]]),
                    x["ref"],
                    x["quantity"],
                    x["units"],
                    x["amount"],
                ]
                for x in d["lines"]
            ],
        ),
        table(
            "行驶依据|Driving basis",
            [
                "至站|To stop",
                "行驶 km|Trip km",
                "在车票数|Onboard",
                "计入或分摊 km|Assigned km",
                "行驶 min|Drive min",
            ],
            [[x["seq"], x["km"], x["orders"], x["share"], x["drive"]] for x in d["legs"]],
        ),
        table(
            "场地时间|Site time",
            [
                "站序|Stop",
                "场站|Site",
                "操作|Operation",
                "到场|Arrival",
                "计时起点|Clock starts",
                "交接开始|Start",
                "离场|Departure",
                "等候 min|Wait min",
                "在场 min|Dwell min",
                "围栏内首次观测|First inside fence",
            ],
            [
                [
                    x["seq"],
                    x["site"],
                    label(routing.STOPS[x["kind"]]),
                    stamp(x["arrive"]),
                    stamp(x["charge_from"]),
                    stamp(x["work"]),
                    stamp(x["leave"]),
                    x["wait"],
                    x["dwell"],
                    stamp(x["entered"]),
                ]
                for x in d["waits"]
            ],
        ),
        table(
            "分摊明细|Allocation",
            ["委托|Order", "权重|Weight", "金额|Amount"],
            [[x["order"], x["basis"], x["amount"]] for x in d["shares"]],
        ),
        table(
            "交接凭据|Receipts",
            ["站序|Stop", "单据|Record", "回执号|Receipt", "版本|Revision", "件数|Pcs"],
            [
                [x["sequence"], x["number"], x["receipt"], x["version"], x["pieces"]]
                for x in d["proofs"]
            ],
        ),
    ]


def compare(d, *, bill=False):
    card, order, data, digest = calculate(d)
    title = card.reference + " · " + card.currency + " " + data["amount"]
    tag = "按实绩|Actual" if data["actual"] else "预排|Planned"
    values = dict(**intake.references(d), snapshot=digest)
    ok = not data["gaps"] and Decimal(data["amount"]) > 0
    return suggestions(
        "new" if bill and ok else "",
        [
            option(
                title,
                "已按合同适用地、作业日、对象和车辆匹配。|Matched by service date, place, party and vehicle.",
                values,
                results(data),
                tag,
            )
        ],
        "逐站核对原始记录。围栏时间仅作比对，百分比以纳入基数的运输费用为准。|Review stop records. Position readings are advisory. Percentages use eligible freight only.",
    )
