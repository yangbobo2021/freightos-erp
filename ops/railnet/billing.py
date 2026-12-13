# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Prepare a rail carrier shipment instruction against a specific consignment edition."""

import re
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..boards.base import group, link, note, option, suggestions, table
from ..boards.freight import amount_text, canonical_digest, ensure
from ..planning import seal, unseal
from ..rail import common as c
from ..rail import notes, papers
from ..rail.models import RailNote
from ..recall import neighbours
from ..regions import COUNTRY_CODES
from . import x12
from .models import RailInstruction

PURPOSE = "rail-404"
PROVINCES = {
    "US": set(
        "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
    ),
    "CA": set("AB BC MB NB NL NS NT NU ON PE QC SK YT".split()),
}
ROUTES = {
    "USUS": "美国境内|USA domestic",
    "CACA": "加拿大境内|Canada domestic",
    "CAUS": "加拿大至美国|Canada to USA",
    "USCA": "美国至加拿大|USA to Canada",
}
ATTACH = {
    "bnsf": "美国境内单车，仅提交计费资料|US domestic, billing information only",
    "USUS": "CN 美国境内，含放车指令|CN US domestic with release",
    "CACA": "CN 加拿大境内，含放车指令|CN Canada domestic with release",
    "CAUS": "CN 加拿大至美国，含放车指令|CN Canada to USA with release",
    "USCA": "CN 美国至加拿大，含放车指令|CN USA to Canada with release",
}


def active(account):
    return account.state == "active" and account.carrier.active


def source(account, n):
    ensure(active(account), "请先核对伙伴档案。")
    ensure(
        n and n.profile == "na" and n.state == "verified" and n.issuer_id == account.carrier_id,
        "请选择本伙伴已核对且待签认的北美运单。",
    )
    notes.fresh(n)
    order = n.plan.order
    ensure(
        order.service == "full" and len(n.facts["wagons"]) == len(n.facts["cargo"]) == 1,
        "本约定仅适用普通货单车、单段、单项原始指令。",
    )
    wagon = n.facts["wagons"][0]
    part = n.facts["cargo"][0]
    ensure(
        wagon["identity"].startswith("mark:")
        and not wagon["container"]
        and part["category"] == "general",
        "请核对北美报告标记与普通货整车范围。",
    )
    initials, serial = re.fullmatch(r"([A-Z]{2,4})([0-9]{1,6})", wagon["vehicle"]).groups()
    route = n.facts["origin"]["place"][:2] + n.facts["destination"]["place"][:2]
    ensure(
        route in ROUTES and (account.profile == x12.CNR or route == "USUS"),
        "不属于本交换约定的线路。",
    )
    ensure(
        all(v["place"][:2] in (route[:2], route[2:]) for v in n.facts["route"]),
        "存在其他国家或地区的经由站，需另行核实。",
    )
    ensure(n.facts["services"][0]["carrier_id"] == n.issuer_id, "本约定限指定伙伴直接承运。")
    code = n.terms["codes"][str(part["part"])]
    ensure(not code.startswith("49"), "请使用专项货物处理流程。")
    template = "bnsf" if account.profile == x12.BNSF else route
    return dict(
        note=n.number,
        edition=n.edition,
        digest=n.digest,
        bill=x12.printable(n.reference, 15 if account.profile == x12.CNR else 30),
        route=route,
        template=template,
        equipment=wagon["vehicle"],
        initials=initials,
        serial=serial,
        stcc=code,
        goods=x12.printable(part["goods"], 50),
        pieces=part["pieces"],
        gross=part["kg"],
        shipper=x12.printable(n.facts["shipper"], 35),
        consignee=x12.printable(n.facts["consignee"], 35),
        shipper_address=x12.printable(n.terms["consignor_address"], 35),
        consignee_address=x12.printable(n.terms["consignee_address"], 35),
    )


def recall(account, n):
    pairs = (
        RailInstruction.objects.filter(
            account=account,
            state="accepted",
            note__plan__order__shipment__customer_id=n.plan.order.shipment.customer_id,
            note__state="accepted",
        )
        .select_related("note")
        .defer("original")
        .order_by("-pk")[:120]
    )
    history = [
        papers.query(v.note.facts, source=v)
        for v in pairs
        if all(
            n.facts[k] == v.note.facts[k] for k in ("origin", "destination", "shipper", "consignee")
        )
        and all(n.terms[k] == v.note.terms[k] for k in ("consignor_address", "consignee_address"))
    ]
    top = [
        (row.source, round(score, 4))
        for row, score in neighbours(papers.query(n.facts), history)
        if score >= 0.74
    ]
    inputs = {}
    groups = []
    for key in (
        "start_city",
        "start_region",
        "start_postal",
        "end_city",
        "end_region",
        "end_postal",
        "pack",
    ):
        rows = [
            r.terms[key]
            for r, s in top
            if key in r.terms and r.summary.get("suggested", {}).get(key) != r.terms[key]
        ]
        if len(rows) >= 2 and len(set(rows)) == 1:
            inputs[key] = rows[0]
    if top:
        groups = [
            table(
                "同线路已接受指令|Prior accepted instructions",
                ["编号|Reference", "相似度|Similarity"],
                [[link(r, "rail-instructions"), f"{s:.0%}"] for r, s in top],
            )
        ]
    return inputs, groups


def propose(board, account, n):
    facts = source(account, n)
    values, tables = recall(account, n)
    token = seal(
        board, account, PURPOSE, dict(note=n.pk, source=canonical_digest(facts), suggested=values)
    )
    summary = group(
        "按运单核实|Consignment data",
        [
            ("运单|Note", link(n, c.NOTES)),
            ("原单号|Bill", facts["bill"]),
            ("设备号|Car", facts["equipment"]),
            ("货物|Commodity", facts["goods"]),
            ("STCC", facts["stcc"]),
            ("件数|Pieces", facts["pieces"]),
            ("毛重 kg|Gross kg", facts["gross"]),
            ("发货人|Shipper", facts["shipper"]),
            ("收货人|Consignee", facts["consignee"]),
        ],
    )
    choices = [
        option(
            ATTACH[facts["template"]],
            ROUTES[facts["route"]],
            dict(snapshot=token, **values),
            [summary, *tables],
        )
    ]
    return suggestions(
        "prepare-" + facts["template"],
        choices,
        "仅在至少两份相似已接受指令一致时建议地名、邮编或包装。净重、单号、代理和授权须逐次核实。|Location and packaging from at least two matching accepted records. Verify weight, control IDs, agents and authority each time.",
        [note("本次生成正式交换文件。|Production file.", "warn")] if account.usage == "P" else [],
    )


def place(data, key, country):
    city = x12.printable(data[key + "_city"], 19, 2)
    region = data[key + "_region"]
    ensure(region in PROVINCES[country], "州、省或地区代码与所在国不符。")
    post = x12.printable(data[key + "_postal"], 10, 5)
    pattern = r"[0-9]{5}(-[0-9]{4})?" if country == "US" else r"[A-Z][0-9][A-Z] ?[0-9][A-Z][0-9]"
    ensure(re.fullmatch(pattern, post), "请核对邮编格式。")
    return [city, region, post, country]


def address(role, name, street, location):
    return [["N1", role, name], ["N3", street], ["N4", *location]]


def cross(rows, info, v):
    ensure(v["origin"] in COUNTRY_CODES, "请核对货物原产地。")
    ensure(re.fullmatch("[0-9]{6,12}", v["hs"]), "请按流向核实税则编码。")
    if v["purchase"]:
        rows.append(["N9", "PO", x12.printable(v["purchase"], 30)])
    if v.get("agreement"):
        rows.append(["N9", "WM", x12.printable(v["agreement"], 30)])
    rows.append(["N9", "HS", v["hs"]])
    if info["route"] == "USCA":
        rows.append(["N9", v["filing"], x12.printable(v["export_ref"], 30)])
    else:
        ensure(
            v["same_importer"] and v["proforma"],
            "须另有进口人资料或不符合所选形式发票约定时，请换用相符约定。",
        )


def render(account, n, data, ids, when):
    info = source(account, n)
    kind = info["template"]
    bnsf = kind == "bnsf"
    cross_border = kind in ("USCA", "CAUS")
    route = info["route"]
    start = place(data, "start", route[:2])
    end = place(data, "end", route[2:])
    local = when.astimezone(ZoneInfo(account.zone))
    bill_date = n.issued.strftime("%Y%m%d")
    ensure(n.issued <= local.date(), "单据日期晚于本地制单时刻。")
    day, hhmm = local.strftime("%Y%m%d"), local.strftime("%H%M")
    ensure(data["authority"] and data["scale"], "请核对交运依据和净重计量资料。")
    pounds = kind in ("USCA", "USUS")
    net = x12.printable(amount_text(Decimal(data["net_lb" if pounds else "net"])), 8)
    kg = Decimal(net) * (Decimal("0.45359237") if pounds else Decimal(1))
    ensure(0 < kg <= Decimal(info["gross"]), "净重超过本票货物毛重，请核对计量单位。")
    carrier = x12.SCAC[account.profile]
    bx = [
        "BX",
        "00",
        "R",
        data["payment"] if bnsf else "PP",
        info["bill"] if kind != "CAUS" else "",
        carrier,
        "L" if pounds else "K",
        "B",
    ]
    if bnsf or cross_border:
        ensure(bnsf or data["section"] == "N", "请核对该跨境约定的 Section 7 选项。")
        bx.append(data["section"])
    if kind == "CAUS":
        bx.extend(["", "", "10", "N", "2"])
    rows = [bx, ["BNX", "S", "", "S"]]
    if bnsf:
        rows.append(["M3", "B", day, hhmm, "LT"])
    else:
        ensure(data["release"], "所选运营方的指令包含放车含义，须核实明确授权。")
        rows.append(["M3", "R", day, hhmm])
    rows.append(["N9", "BM", info["bill"], "", bill_date])
    if cross_border:
        cross(rows, info, data)
    rows.append(["N7", info["initials"], info["serial"], net, "N", "", "", "", "", "", "", "RR"])
    if data["seal"]:
        rows.append(["M7", x12.printable(data["seal"], 15, 2)])
    if cross_border:
        ensure(data["seal"], "当前跨境约定要求核实封志。")
    rows.extend([["F9", *["", *start[:2]]], ["D9", "", *end[:2]]])
    ensure(re.fullmatch(r"[0-9]{10}", data["phone"]), "请按本约定核实十位电话。")
    rows.extend(address("SH", info["shipper"], info["shipper_address"], start))
    contact = [
        "PER",
        "NT" if bnsf else "IC",
        x12.printable(data["contact"], 60),
        "TE",
        data["phone"],
    ]
    if not bnsf:
        ensure(
            re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", data["email"]),
            "请核对托运联系人邮箱。",
        )
        contact.extend(["EM", x12.printable(data["email"], 80)])
    rows.append(contact)
    rows.extend(address("CN", info["consignee"], info["consignee_address"], end))
    if not bnsf:
        rows.extend(address("PF", info["shipper"], info["shipper_address"], start))
    if cross_border:
        broker = place(data, "broker", route[2:])
        rows.extend(
            address(
                "XQ" if kind == "USCA" else "XU",
                x12.printable(data["broker"], 35),
                x12.printable(data["broker_address"], 35),
                broker,
            )
        )
    route_row = ["R2", carrier, "S"]
    if bnsf:
        route_row.extend(["", "", "", "R"])
    rows.extend([route_row, ["LX", "1"], ["L5", "1", info["goods"], info["stcc"], "T"]])
    if bnsf:
        rows.append(["L0", "1", "", "", "", "", "", "", "1", "CLD"])
        rows.append(
            [
                "PI",
                data["price_kind"],
                x12.printable(data["price"], 30),
                "",
                "",
                carrier,
                x12.printable(data["price_issuer"], 10),
            ]
        )
    else:
        ensure(
            info["pieces"] <= 99999 and re.fullmatch("[A-Z0-9]{3}", data["pack"]),
            "请核实申报件数和三位包装代码。",
        )
        rows.append(["L0", "1", "", "", net, "N", "", "", str(info["pieces"]), data["pack"]])
        if data["measurement"]:
            ensure(data["density"], "请核对密度。")
            rows.extend(
                [
                    ["MEA", "AI", "VOL", data["measurement"], "CR", "", "", "15"],
                    ["MEA", "", "VWT", data["density"], "KC", "", "", "15"],
                ]
            )
        else:
            ensure(not data["density"], "请同时提供体积。")
    if kind == "CAUS":
        ensure(
            info["pieces"] <= 99999 and re.fullmatch("[A-Z0-9]{2}", data["unit"]),
            "请核对形式发票数量和单位。",
        )
        ensure(2 <= len(data["value"]) <= 9, "请核对发票金额和有效位数。")
        rows.extend(
            [
                [
                    "X1",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    data["origin"],
                    "",
                    "",
                    str(info["pieces"]),
                    data["value"],
                    "",
                    data["unit"],
                ],
                ["XH", data["currency"]],
            ]
        )
    raw = x12.wrap(account, ids, when, rows)
    return raw, dict(
        info,
        segments=len(rows) + 2,
        net=net,
        unit="lb" if pounds else "kg",
        kg=amount_text(kg),
        scac=carrier,
        original=n.digest,
        control=ids[0],
    )


def prepare(board, account, d, kind, when):
    plan = unseal(board, account, PURPOSE, d.pop("snapshot"))
    n = RailNote.objects.filter(workspace=account.workspace, pk=plan["note"]).first()
    info = source(account, n)
    ensure(
        kind == info["template"] and canonical_digest(info) == plan["source"],
        "运单或伙伴范围变动，请重新核实。",
    )
    ids = [d.pop(k) for k in ("interchange", "batch", "transaction")]
    evidence = d.pop("evidence")
    for key in ("measurement", "density"):
        if d.get(key):
            d[key] = x12.printable(amount_text(d[key]), 10)
    terms = {k: str(v) if isinstance(v, Decimal) else v for k, v in d.items()}
    output, summary = render(account, n, terms, ids, when)
    return dict(
        note=n,
        terms=terms,
        original=output,
        summary=dict(summary, suggested=plan["suggested"]),
        generated=when,
        evidence=evidence,
        interchange=ids[0],
        batch=ids[1],
        transaction=ids[2],
    )
