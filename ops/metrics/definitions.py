# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Measures, dimensions and source rows for the operational reporting API."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..money import formatted, rounded

MISSING = "~"
DIMENSIONS = {
    "model_purpose": "调用目的|Request purpose",
    "model_scope": "提交范围|Data shared",
    "model_status": "响应状态|Response status",
    "model_version": "模型版本|Model version",
    "intake_current": "当前用途|Current workflow",
    "intake_route": "办理用途|Chosen workflow",
    "intake_hint": "建议用途|Suggested workflow",
    "intake_progress": "办理进度|Processing status",
    "intake_medium": "原件形式|Source format",
    "fee_gap": "计费缺项|Billing gap",
    "ar_basis": "应收依据|AR basis",
    "ap_basis": "应付依据|AP basis",
    "billing_phase": "制单进度|Billing phase",
    "bill_run": "制单批次|Billing run",
    "preparer": "制单人|Preparer",
    "wait_bucket": "签收待开时长|Wait after delivery",
    "party": "往来方|Counterparty",
    "event": "凭证类型|Voucher event",
    "side": "收付方向|Account side",
    "item": "费用项目|Charge item",
    "currency": "费用原币|Source currency",
    "contract": "承运合同|Carrier contract",
    "job": "单票|Shipment",
    "band": "账龄分档|Aging bucket",
    "pass_through": "代收代付|Pass-through",
    "relation": "办理关系|Relationship",
    "channel": "申请方式|Submission channel",
    "reply_channel": "回执方式|Reply channel",
    "reply": "承运回复|Carrier response",
    "selection": "选择结果|Decision",
    "feedback": "经办反馈|Staff feedback",
    "assessment": "最新复盘|Latest assessment",
    "factor": "主要因素|Main factor",
    "strategy": "比选策略|Objective",
    "engine": "建议引擎|Decision engine",
    "attention": "跟进建议|Follow-up",
    "history_size": "历史样本|Reference size",
    "booked_by": "订舱方|Booked by",
    "aircraft": "机型|Aircraft",
    "leg": "航段类型|Leg type",
    "flight": "航班号|Flight code",
    "vessel": "船名|Vessel",
    "voyage": "航次|Voyage",
    "reviewer": "审核人|Reviewer",
    "customer_reply": "客户答复|Customer reply",
    "mode": "运输方式|Mode",
    "direction": "业务方向|Direction",
    "category": "货类|Cargo type",
    "equipment": "装载单元|Equipment",
    "customer": "客户|Customer",
    "owner": "负责人|Owner",
    "team": "经办团队|Handling team",
    "carrier": "承运人|Carrier",
    "lane": "线路|Trade lane",
    "origin": "起运地|Origin",
    "destination": "目的地|Destination",
    "from_country": "起运国家或地区|Origin country or region",
    "to_country": "目的国家或地区|Destination country or region",
    "stage": "业务状态|Status",
    "consol": "集运|Consolidation",
    "service": "服务类型|Service",
    "service_case": "服务工单|Service case",
    "incoterm": "贸易术语|Incoterm",
    "kind": "类别|Type",
    "state": "状态|State",
    "priority": "优先级|Priority",
    "office": "公司或分支|Office",
}
LANE = ("lane", "origin", "destination", "from_country", "to_country")
TRADE = ("mode", "direction", "category", "customer", "carrier", *LANE, "equipment")
JOBS = (*TRADE, "stage", "owner", "consol", "incoterm")


def dim(key, label=None):
    if key is None or key == "":
        return (MISSING, "")
    value = str(key)
    # Keep empty, literal "~" and user-entered labels separate in groups.
    return (
        ("~" + value) if value.startswith("~") else value,
        str(label if label is not None else key),
    )


def lane(row):
    return dict(
        origin=dim(row.origin),
        destination=dim(row.destination),
        lane=dim(row.origin + "-" + row.destination, row.origin + " → " + row.destination),
        from_country=dim(row.origin[:2]),
        to_country=dim(row.destination[:2]),
    )


def who(person):
    return dim(person.pk, person.user.username) if person else dim(None)


def job_dimensions(j):
    c = j.consol
    return shipment_dimensions(j, who(j.owner), c.number if c else None, c.carrier if c else None)


def shipment_dimensions(j, owner, master, carrier):
    return dict(
        **lane(j),
        mode=dim(j.mode),
        direction=dim(j.direction),
        category=dim(j.category),
        customer=dim(j.customer_id, j.customer_name),
        owner=owner,
        carrier=dim(carrier),
        equipment=dim(j.equipment),
        stage=dim(j.stage),
        incoterm=dim(j.incoterm),
        consol=dim(j.consol_id, master),
    )


def extra(label, value, href=""):
    return (label, str(value) if value is not None else "", href)


@dataclass(slots=True)
class Fact:
    day: date
    number: str
    href: str
    dims: dict
    values: dict
    details: list = field(default_factory=list)
    ref: str = ""
    # Optional in-process source for a follow-up. Never serialized by the report.
    source: object = None

    def matches(self, term):
        return (
            not term
            or term in self.number.casefold()
            or term in self.ref.casefold()
            or any(term in label.casefold() for _, label in self.dims.values())
        )


@dataclass(frozen=True, slots=True)
class Measure:
    key: str
    title: str
    unit: str = ""
    mode: str = "sum"
    places: int = 0
    note: str = ""
    base: str = ""
    monetary: bool = False
    ratio_unit: str = ""

    def describe(self):
        return dict(
            key=self.key,
            title=self.title,
            unit=self.unit,
            mode=self.mode,
            places=self.places,
            note=self.note,
        )

    def value(self, values):
        if self.mode == "count":
            return 1
        x = values.get(self.key)
        if self.mode == "distinct" and not x:
            return None
        return x

    def individual(self, values):
        x = self.value(values)
        if x is None:
            return None
        if self.mode == "distinct":
            return str(len(set(x)))
        if self.mode == "rate":
            return "100" if x else "0"
        if self.mode == "ratio":
            base = values.get(self.base)
            if not base:
                return None
            x = Decimal(x) * 100 / Decimal(base)
        if self.monetary:
            return formatted(x, self.unit)
        return str(rounded(int(x) if isinstance(x, bool) else x, self.places))


def count(key, title, note=""):
    return Measure(key, title, mode="count", note=note)


def distinct(key, title, note=""):
    return Measure(key, title, mode="distinct", note=note)


def rate(key, title, note=""):
    return Measure(key, title, "%", mode="rate", places=2, note=note)


def mean(key, title, unit="天|days", note=""):
    return Measure(key, title, unit, mode="mean", places=2, note=note)


@dataclass(frozen=True, slots=True)
class Report:
    key: str
    title: str
    note: str
    dates: dict
    dimensions: tuple
    measures: tuple
    rows: Callable
    group: str
    metric: str = ""
    commercial: bool = False
    future: bool = False
    financial: bool = False
    snapshot: bool = False
    roles: tuple = ()

    def available(self, role, commercial):
        return (not self.roles or role in self.roles) and (not self.commercial or commercial)

    def metadata(self):
        return dict(
            key=self.key,
            title=self.title,
            note=self.note,
            dates=self.dates,
            dimensions={k: DIMENSIONS[k] for k in self.dimensions},
            measures=[m.describe() for m in self.measures],
            group=self.group,
            metric=self.metric or self.measures[0].key,
            commercial=self.commercial,
            future=self.future,
            financial=self.financial,
            snapshot=self.snapshot,
        )


class Stat:
    __slots__ = ("measure", "seen", "n", "total", "den")

    def __init__(self, m):
        self.measure = m
        self.seen = set() if m.mode == "distinct" else None
        self.n = 0
        self.total = 0
        self.den = 0

    def include(self, x, values):
        if x is None:
            return
        self.n += 1
        m = self.measure
        if m.mode == "distinct":
            self.seen.update(x)
        else:
            self.total += x
            if m.mode == "ratio":
                self.den += values.get(m.base, 0)

    def result(self):
        m = self.measure
        n = self.n
        value = self.total
        if m.mode == "distinct":
            value = len(self.seen)
        elif m.mode in ("rate", "mean", "ratio"):
            divisor = self.den if m.mode == "ratio" else n
            value = Decimal(value) * (1 if m.mode == "mean" else 100) / divisor if divisor else None
        elif m.mode == "observed" and not n:
            value = None
        return dict(
            n=n,
            value=(
                formatted(value, m.unit) if m.monetary else format(rounded(value, m.places), "f")
            )
            if value is not None
            else None,
            **(
                dict(
                    sum=formatted(self.total, m.ratio_unit)
                    if m.ratio_unit
                    else format(self.total, "f")
                    if isinstance(self.total, Decimal)
                    else str(self.total),
                    denominator=formatted(self.den, m.ratio_unit)
                    if m.ratio_unit
                    else str(self.den if m.mode == "ratio" else n),
                )
                if m.mode in ("rate", "mean", "ratio")
                else {}
            ),
        )


class Totals:
    __slots__ = ("stats", "count")

    def __init__(self, measures):
        self.count = 0
        self.stats = [Stat(m) for m in measures]

    def add(self, values):
        self.count += 1
        for col in self.stats:
            col.include(col.measure.value(values), values)

    def summary(self):
        return dict(count=self.count, measures={x.measure.key: x.result() for x in self.stats})
