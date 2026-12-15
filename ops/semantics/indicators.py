# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Business dates, derived fields and denominators in the shared vocabulary."""

from dataclasses import dataclass

from ..foundation.roles import COMMERCIAL
from .catalogue import INTERNAL


@dataclass(frozen=True)
class Indicator:
    name: str
    title: str
    unit: str
    note: str
    type: str = "decimal"
    roles: tuple = INTERNAL

    def public(self, subject):
        return dict(
            key=self.name,
            title=self.title.split("|"),
            unit=self.unit,
            type=self.type,
            source=subject.resource + "." + self.name,
            note=self.note.split("|"),
            computed=True,
            relation=None,
            choices=[],
            time="calendar" if self.type == "date" else "",
        )


def accounting(name, title, description, unit="actual_currency", field_type="decimal"):
    return Indicator(name, title, unit, description, field_type, COMMERCIAL)


COUNTRIES = (
    Indicator(
        "from_country",
        "起运国家或地区|Origin country",
        "ISO 3166-1 alpha-2",
        "取起运地点代码前两位。|First two characters of the origin code.",
        "text",
    ),
    Indicator(
        "to_country",
        "目的国家或地区|Destination country",
        "ISO 3166-1 alpha-2",
        "取目的地点代码前两位。|First two characters of the destination code.",
        "text",
    ),
)
FINANCIAL = (
    accounting(
        "actual_currency",
        "业务计价币|Reporting currency",
        "同币种或指定的已批准汇率表。|Single native currency or an explicitly approved rate sheet.",
        "ISO 4217",
        "text",
    ),
    accounting(
        "actual_revenue",
        "已开未税收入|Net billed revenue",
        "有效已开应收扣除调整后税额。|Effective billed AR less adjusted tax.",
    ),
    accounting(
        "actual_cost",
        "已开未税成本|Net billed cost",
        "有效已开应付扣除调整后税额。|Effective billed AP less adjusted tax.",
    ),
    accounting(
        "actual_profit",
        "实际业务毛利|Actual gross profit",
        "应收应付均已开账的未税差额，不含代收代付。|Net difference once both sides are fully billed, excluding pass-throughs.",
    ),
    accounting(
        "margin_pct",
        "实际毛利率|Actual gross margin",
        "实际业务毛利除以未税收入。收入须为正且原币可比。|Actual gross profit over positive net revenue in comparable units.",
        "%",
    ),
    accounting(
        "destination_estimate",
        "目的地原预估|Initial destination estimate",
        "明确归入目的地的应付行在开账前的原预估。|Pre-bill estimates on explicitly assigned destination AP lines.",
    ),
    accounting(
        "destination_cost",
        "目的地未税成本|Net destination cost",
        "明确归入目的地的有效应付扣除调整后税额。|Effective destination AP net of adjusted tax.",
    ),
    accounting(
        "destination_overrun_pct",
        "目的地超支率|Destination overrun",
        "目的地未税成本减原预估后除以原预估。缺分类、估价或入账依据时不推算。|Net destination cost less estimate, divided by estimate. Requires classification, posting and baseline.",
        "%",
    ),
)
DATES = (
    Indicator(
        "opened_on",
        "建单日|Opened",
        "day",
        "延续业务按原开单日，其他按机构当地建单日。|Original opening day for migrated jobs, otherwise office-local creation date.",
        "date",
    ),
    Indicator(
        "departed_on",
        "实际启运日|Departed",
        "day",
        "首次有效启运记录。|First recorded departure.",
        "date",
    ),
    Indicator(
        "arrived_on",
        "实际到达日|Arrived",
        "day",
        "首次有效到达记录。|First recorded arrival.",
        "date",
    ),
    Indicator(
        "delivered_on",
        "签收日|Delivered",
        "day",
        "首次有效签收记录。|First recorded delivery.",
        "date",
    ),
    Indicator(
        "arrival_delay",
        "抵达偏差|Arrival variance",
        "day",
        "实际抵达日减当前预计抵达日，缺日期不推定。|First arrival less current scheduled arrival. Requires both dates.",
        "integer",
    ),
    Indicator(
        "on_time",
        "按期抵达|On-time arrival",
        "",
        "首次到达日不晚于当前计划日。缺任一日期不计。|First arrival no later than current ETA. Both dates required.",
        "boolean",
    ),
)
AGING = (
    Indicator(
        "late_days",
        "逾期天数|Days overdue",
        "day",
        "以机构今天相对到期日计算，只对未结记录计算。|Office-local days beyond due date for open items.",
        "integer",
    ),
)
EXTRA = {
    "shipments": (*COUNTRIES, *DATES, *FINANCIAL),
    "quotes": COUNTRIES,
    "consols": COUNTRIES,
    "legs": COUNTRIES,
    "charges": AGING,
    "tasks": AGING,
}
MONEY = {x.name for x in FINANCIAL}
TRANSPORT = {x.name for x in DATES}


def available(subject, role):
    return {
        item.name: item
        for item in EXTRA.get(subject.key, ())
        if role in item.roles and role in subject.roles
    }
