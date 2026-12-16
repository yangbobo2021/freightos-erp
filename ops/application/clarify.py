# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Draft questions only for unresolved customer facts."""

REQUIRED = (
    "mode",
    "direction",
    "origin",
    "destination",
    "category",
    "equipment",
    "quantity",
    "goods",
)


ASK = {
    "ready_on": ("备货日期", "cargo ready date"),
    "deliver_by": ("期望送达日期", "requested delivery date"),
    "incoterm": ("贸易术语及约定地点", "Incoterm and named place"),
    "mode": ("运输方式", "transport mode"),
    "direction": ("进出口方向或境内、中转安排", "direction or transit arrangement"),
    "origin": ("起运地及交货地点", "origin and handover point"),
    "destination": ("目的地及交付地点", "destination and delivery point"),
    "category": ("货物类别及特殊要求", "cargo category and special handling"),
    "goods": ("品名", "description of goods"),
    "equipment": ("包装或装载单元", "packaging or equipment type"),
    "quantity": ("装载单元数量", "number of units"),
    "weight": ("含包装毛重（千克）", "gross weight including packaging (kg)"),
    "volume": (
        "总毛体积（立方米）或各件外尺寸、件数和单位",
        "total volume (m³), or dimensions, count and units",
    ),
}


def questions(data):
    if data["block"] != "missing":
        return {}
    needs = [ASK[key] for key in dict.fromkeys(data["missing"]) if key in ASK]
    if not needs:
        return {}
    facts = data["facts"]
    lane = ""
    if facts.get("origin") and facts.get("destination"):
        lane = f" {facts['origin']} → {facts['destination']} "
    zh = "、".join(row[0] for row in needs)
    en = "\n".join("• " + row[1] for row in needs)
    return {
        "zh": f"您好，感谢您的{lane}询价。为核实运价与时效，烦请补充{zh}。如装箱单或委托书有更新，请一并附上最新版本。谢谢！",
        "en": f"Thank you for your{lane or ' '}enquiry. To check rates and transit time, could you confirm the following details?\n{en}\nPlease attach any revised packing list or shipping instructions. Thank you.",
    }
