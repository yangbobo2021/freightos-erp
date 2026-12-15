# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Freight profiles shared by intake, sales, operations and reporting."""

from django.db import models


class CostStage(models.TextChoices):
    UNCLASSIFIED = "unclassified", "未分类"
    ORIGIN = "origin", "起运地"
    CARRIAGE = "carriage", "干线运输"
    DESTINATION = "destination", "目的地"
    OTHER = "other", "其他费用"


class Mode(models.TextChoices):
    OCEAN = "ocean", "海运"
    AIR = "air", "空运"
    ROAD = "road", "公路"
    RAIL = "rail", "铁路"
    RIVER = "river", "内河"
    MULTIMODAL = "multimodal", "多式联运"
    PARCEL = "parcel", "快递"


class Direction(models.TextChoices):
    EXPORT = "export", "出口"
    IMPORT = "import", "进口"
    DOMESTIC = "domestic", "境内"
    TRANSIT = "transit", "过境"
    CROSS = "cross_trade", "第三国"


class Category(models.TextChoices):
    GENERAL = "general", "普货"
    COLD = "cold", "温控"
    FRESH = "fresh", "鲜活易腐"
    MEDICAL = "medical", "医药"
    HAZARDOUS = "hazardous", "危险品"
    VALUABLE = "valuable", "贵重"
    FRAGILE = "fragile", "易碎"
    LIQUID = "liquid", "液体"
    BULK = "bulk", "散货"
    PROJECT = "project", "工程大件"
    VEHICLE = "vehicle", "车辆"
    LIVE = "live", "活体"
    FOOD = "food", "食品"
    ELEC = "electronics", "电子产品"
    FASHION = "fashion", "服饰"
    BONDED = "bonded", "保税"
    MAIL = "mail", "邮件"
    HOUSEHOLD = "household", "个人物品"
    SPECIAL = "special", "其他特殊货物"


class Basis(models.TextChoices):
    UNIT = "unit", "按运输单元"
    JOB = "job", "按票"
    KG = "kg", "毛重 kg"
    CBM = "cbm", "体积 m³"
    CHARGEABLE = "chargeable", "计费重量 kg"
    WM = "wm", "计费吨 W/M"


CONTAINERS = "20GP 40GP 40HQ 45HQ 20RF 40RF 20OT 40OT 20FR 40FR 20TK 40TK".split()
WATER = [*CONTAINERS, "LCL", "BULK", "BREAK", "RORO", "CHARTER"]
UNITS = {
    Mode.OCEAN: WATER,
    Mode.AIR: ["LOOSE", "ULD", "PALLET", "PIECE", "CHARTER"],
    Mode.ROAD: ["FTL", "LTL", "PALLET", "PIECE", "BULK", "TANK", *CONTAINERS],
    Mode.RAIL: [*CONTAINERS, "WAGON", "TRAIN", "LCL", "BULK", "PALLET", "TANK"],
    Mode.RIVER: WATER,
    Mode.PARCEL: ["PIECE", "BAG", "PALLET"],
}
UNITS[Mode.MULTIMODAL] = list(dict.fromkeys(code for group in UNITS.values() for code in group))
EQUIPMENT = [(code, code) for code in UNITS[Mode.MULTIMODAL]]
# Evidence is a reference to a human review, never automatic regulatory clearance.
REVIEWED = {
    Category.COLD,
    Category.MEDICAL,
    Category.HAZARDOUS,
    Category.LIVE,
    Category.VALUABLE,
    Category.PROJECT,
    Category.SPECIAL,
}
LABELS = {
    Mode.OCEAN: "Ocean freight",
    Mode.RIVER: "Inland waterway freight",
    Mode.AIR: "Air freight",
    Mode.ROAD: "Road freight",
    Mode.RAIL: "Rail freight",
    Mode.MULTIMODAL: "Multimodal freight",
    Mode.PARCEL: "Parcel delivery",
}
LANE_FIELDS = ("origin", "destination", "mode", "direction")
TARIFF_FIELDS = (
    *LANE_FIELDS,
    "equipment",
    "category",
    "currency",
    "carrier",
    "buy",
    "basis",
    "divisor",
    "increment",
    "breaks",
    "minimum_buy",
    "minimum_sell",
)


def itinerary(direction):
    steps = ["draft", "booked"]
    if direction != Direction.IMPORT:
        steps.append("loaded")
    if direction not in (Direction.IMPORT, Direction.DOMESTIC):
        steps.append("cleared")
    steps.extend(("departed", "arrived"))
    if direction == Direction.IMPORT:
        steps.append("cleared")
    elif direction in (Direction.TRANSIT, Direction.CROSS):
        steps.append("released")
    return [*steps, "delivered", "closed"]


def actual_itinerary(job):
    steps = itinerary(job.direction)
    if job.stage == "undelivered":
        history = getattr(job, "closure_history", None)
        completed = {e.stage for e in (job.milestones.all() if history is None else history)}
        return [s for s in steps if s == "draft" or s in completed] + ["undelivered"]
    return steps


def reached(job, stage):
    steps = actual_itinerary(job)
    return stage in steps and job.stage in steps and steps.index(job.stage) >= steps.index(stage)


def next_step(job):
    steps = itinerary(job.direction)
    if job.stage in steps[:-1]:
        return steps[steps.index(job.stage) + 1]
    return None


STAGE_LABELS = {
    "draft": ("待订舱", "Awaiting booking"),
    "booked": ("已订舱", "Booked"),
    "loaded": ("已装箱", "Loaded"),
    "cleared": ("已放行", "Cleared"),
    "departed": ("运输中", "In transit"),
    "arrived": ("已到达", "Arrived"),
    "released": ("目的地已放行", "Destination cleared"),
    "delivered": ("已签收", "Delivered"),
    "closed": ("已结案", "Closed"),
    "undelivered": ("未交付结案", "Closed without delivery"),
    "cancelled": ("已取消", "Cancelled"),
}


def stage_words(job, code=None):
    """Public meaning of a business milestone, shared by the proposal, draft and evidence."""
    return milestone_label(code or job.stage, job.direction, job.equipment, job.mode)


def milestone_label(code, direction, equipment, mode):
    if direction == Direction.IMPORT:
        if code == "draft":
            return "待预报", "Awaiting pre-alert"
        if code == "booked":
            return "已预报", "Pre-alerted"
    if code == "loaded" and equipment not in CONTAINERS:
        return "已装载", "Loaded"
    if code == "arrived" and mode in (Mode.OCEAN, Mode.RIVER):
        return "已到港", "Arrived"
    return STAGE_LABELS[code]
