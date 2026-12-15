# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Display controlled dimension names without translating a party or document reference."""

from ..models import Stage
from ..movement import Category, Direction, Mode, milestone_label

PAIRED = frozenset(
    (
        "model_purpose",
        "model_scope",
        "model_status",
        "intake_route",
        "intake_current",
        "intake_hint",
        "intake_progress",
        "intake_medium",
        "fee_gap",
        "ar_basis",
        "ap_basis",
        "billing_phase",
        "wait_bucket",
        "state",
        "kind",
        "service",
        "relation",
        "reply",
        "channel",
        "reply_channel",
        "attention",
        "history_size",
        "booked_by",
        "customer_reply",
        "selection",
        "strategy",
        "factor",
        "feedback",
        "assessment",
        "event",
        "leg",
    )
)
CHOICES = {
    "mode": dict(Mode.choices),
    "direction": dict(Direction.choices),
    "stage": {
        **dict(Stage.choices),
        "draft": "待订舱或预报",
        "booked": "已订舱或预报",
        "loaded": "已装载",
        "arrived": "已到达",
    },
    "category": dict(Category.choices),
    "side": {"AR": "应收", "AP": "应付"},
    "priority": {"high": "紧急", "normal": "普通"},
    "pass_through": {"yes": "代收代付", "no": "常规费用"},
    "band": {
        "current": "未逾期",
        "late30": "1–30 天",
        "late60": "31–60 天",
        "late90": "61–90 天",
        "older": "超过 90 天",
    },
    "state": {
        "draft": "待审批",
        "approved": "已批准",
        "rejected": "已退回",
        "won": "已成交",
        "void": "已作废",
        "expired": "已过期",
        "estimated": "预估",
        "invoiced": "待核销",
        "paid": "已结清",
    },
}
ENGLISH = {
    "mode": {"river": "Inland waterway"},
    "direction": {"cross_trade": "Cross-trade"},
    "category": {
        "cold": "Temperature controlled",
        "fresh": "Perishable",
        "medical": "Healthcare",
        "hazardous": "Dangerous goods",
        "project": "Project cargo",
        "vehicle": "Vehicles",
        "live": "Live animals",
        "fashion": "Apparel",
        "household": "Personal effects",
        "special": "Other special cargo",
    },
    "stage": {
        "draft": "Awaiting booking or pre-alert",
        "booked": "Booked or pre-alerted",
        "undelivered": "Closed without delivery",
        "cleared": "Goods released",
        "departed": "In transit",
        "released": "Destination release",
    },
    "state": {
        "draft": "In review",
        "rejected": "Returned",
        "void": "Voided",
        "estimated": "Estimate",
        "invoiced": "Unsettled",
        "paid": "Settled",
    },
    "side": {"AR": "Receivable", "AP": "Payable"},
    "pass_through": {"yes": "Pass-through", "no": "Operating"},
    "band": {
        "current": "Not overdue",
        "late30": "1–30 days",
        "late60": "31–60 days",
        "late90": "61–90 days",
        "older": "Over 90 days",
    },
}


def caption(kind, value, en, dimensions=None):
    if kind == "stage" and value in Stage.values and dimensions and "direction" in dimensions:

        def code(key):
            return dimensions.get(key, {}).get("key")

        return milestone_label(value, code("direction"), code("equipment"), code("mode"))[en]
    if kind in PAIRED and "|" in value:
        zh, _, english = value.partition("|")
        return english if en else zh
    choices = CHOICES.get(kind)
    if not choices or value not in choices:
        return value
    if en:
        return ENGLISH.get(kind, {}).get(value, value.replace("_", " ").capitalize())
    return choices[value]
