# SPDX-FileCopyrightText: 2026 yangbobo2021
"""CIT ECN 1.4 direct interchange. Compare a carrier's copy to an accepted joint note."""

import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from django.utils import timezone
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import amount_text, canonical_digest, ensure
from ..rail import notes
from ..regions import COUNTRY_CODES
from . import ecn_schema as schema
from .eurasia import add, flatten
from .telematics import iso, timestamp

TYPES = {
    "PRN": "承运预告|Pre-advice",
    "INFE": "运单信息更新|Information",
    "ECN": "电子共同运单交接|Electronic handover",
    "ACK": "确认交接|Acknowledgement",
    "NACK": "拒绝交接|Refusal",
    "AOD": "交付通知|Advice of delivery",
}
DIRECTION = {"to_smgs": "CIM-SMGS", "to_cim": "SMGS-CIM"}
SIDES = {"offer": "向对方交出|Offer", "take": "接收对方|Receive"}
ANSWERS = ("ACK", "NACK")


def digit(word, size):
    return bool(re.fullmatch("[0-9]{" + str(size) + "}", word) and int(word))


def scope(a):
    n = a.note
    t = a.terms
    ensure(
        n.profile == "joint"
        and n.state == "accepted"
        and n.medium == "electronic"
        and n.boundary_id,
        "请选已签认且注明转换站的电子共同运单。",
    )
    ensure(a.partner.active and n.issuer.active, "请核对伙伴状态。")
    ensure(notes.unique_digest(n) == n.digest, "共同运单摘要不符。")
    ensure(
        all(digit(v, 4) for v in [a.local, a.remote, a.own, a.other])
        and a.local != a.remote
        and a.own != a.other,
        "请按实际注册核对四位系统及承运人代码。",
    )
    ensure(
        digit(a.dossier, 19) and int(a.dossier[:4]) and a.dossier[4:6] == "20", "请核实十九位档号。"
    )
    try:
        when = datetime.strptime(a.dossier[4:12], "%Y%m%d").date()
    except ValueError as exc:
        raise ValidationError("档号中的日期无效。") from exc
    ensure(when <= timezone.localdate(), "档号日期尚未到达。")
    ensure(
        re.fullmatch("[0-9]{6,10}", n.reference) and int(n.reference),
        "本约定使用六至十位数字运单号。",
    )
    ensure(
        t["ship_country"] in COUNTRY_CODES and t["delivery_country"] in COUNTRY_CODES,
        "请核实双方地址的国家代码。",
    )
    ensure(timestamp(t["conversion"]) >= n.accepted_at, "请核实转换时刻。")
    ensure(
        all(digit(n.facts[k]["code"], 6) for k in ("origin", "destination", "boundary")),
        "本约定须按六位数字站码核对发到站及转换站。",
    )
    ensure(
        all(
            x["category"] == "general" and digit(n.terms["codes"].get(str(x["part"]), ""), 6)
            for x in n.facts["cargo"]
        ),
        "本约定用于有六位 NHM 的普通货。",
    )
    outward = n.terms["transition"] == "to_smgs"
    ensure(t["destination_rail" if outward else "origin_rail"], "请填写 SMGS 一侧端站的铁路简称。")
    ensure(outward or t["destination_uic"], "请填写 CIM 到站数字国码。")
    return canonical_digest(
        n.digest,
        n.receipt,
        n.accepted_at,
        a.local,
        a.remote,
        a.own,
        a.other,
        a.usage,
        a.side,
        a.dossier,
        a.agreement,
        a.partner_id,
        t,
    )


def cars(n):
    by_leg = defaultdict(dict)
    goods = defaultdict(list)
    for x in n.facts["cargo"]:
        goods[x["mark"]].append(x)
    for w in n.facts["wagons"]:
        ensure(
            digit(w["vehicle"], 12) and not w["container"], "当前双边约定仅限十二位货车号的车载货。"
        )
        by_leg[w["leg"]][w["mark"]] = w["vehicle"]
    sets = []
    for step, marks in sorted(by_leg.items()):
        if sets and sets[-1][0] == marks:
            continue
        if sets:
            service = next(item for item in n.facts["services"] if item["seq"] == step)
            ensure(
                len(sets) == 1 and service["origin"] == n.facts["boundary"]["code"],
                "换车须与本单转换站一致。",
            )
        grouped = defaultdict(list)
        for mark, serial in sorted(marks.items()):
            grouped[serial].extend(goods[mark])
        sets.append((marks, grouped))
    return [group for _, group in sets]


def charges(root, a):
    f = a.note.facts
    t = a.terms
    outward = a.note.terms["transition"] == "to_smgs"
    for i, tag in enumerate(("CIM", "SMGS") if outward else ("SMGS", "CIM")):
        endpoints = [("origin", "boundary"), ("boundary", "destination")][i]
        row = add(add(root, "ChargingSection"), tag)
        for side, key in zip(("Start", "End"), endpoints, strict=True):
            station = add(row, side)
            if tag == "CIM":
                add(station, "UICCountryCode", t[key + "_uic"])
            else:
                add(station, "RailwayAbbreviation", t[key + "_rail"])
            add(station, "StationCode", f[key]["code"])
        if tag == "CIM":
            add(row, "CurrencyCode", t["currency"])
        else:
            add(row, "ItemNo", t["item"])
            add(row, "ChargeableMass", t["charged"])
            add(row, "KM", t["km"])
            tariff = add(row, "Tariff")
            add(tariff, "TariffNumber", t["tariff"])
            add(tariff, "CurrencyOfTransitTariff", t["transit"])
            add(tariff, "CurrencyConsignor", t["prepaid"])
            add(tariff, "CurrencyConsignee", t["collect"])


def goods_node(root, n):
    for i, group in enumerate(cars(n), 1):
        for number, cargo in group.items():
            wagon = add(root, "Wagon" + str(i))
            add(add(add(wagon, "WagonDetails"), "Shared"), "WagonNumber", number)
            for row in cargo:
                line = add(add(wagon, "Good"), "Shared")
                add(line, "GoodDescription", row["goods"])
                add(line, "NHMCode", n.terms["codes"][str(row["part"])])
                add(line, "GrossMass", row["kg"])
                packing = add(line, "Packing")
                ensure(1 <= len(row["packing"]) <= 2, "请核对原运单的包装代码，须为一至两位。")
                add(packing, "NatureOfPacking", row["packing"])
                add(packing, "NumberOfPackages", row["pieces"])
                add(packing, "PackageIdentification", row["mark"])


def content(a):
    n = a.note
    f = n.facts
    t = a.terms
    kg = sum(Decimal(x["kg"]) for x in f["cargo"])
    root = ET.Element("ECNConsignment")
    customers = add(root, "Customers")
    for role, key, prefix in (
        ("Consignor", "shipper", "ship"),
        ("Consignee", "consignee", "delivery"),
    ):
        customer = add(add(customers, role), "Shared")
        add(customer, "Name", f[key])
        add(customer, "City", t[prefix + "_city"])
        street = n.terms["consignor_address" if key == "shipper" else "consignee_address"]
        ensure(len(street) <= 35, "原运单地址超出本约定的 35 字符，请核实伙伴约定。")
        add(customer, "Street", street)
        add(customer, "CountryCode", t[prefix + "_country"])
    station = add(add(root, "DeliveryPoint"), "Shared")
    add(station, "StationText", f["destination"]["name"])
    add(station, "StationCode", f["destination"]["code"])
    station = add(add(root, "AcceptancePoint"), "Shared")
    add(station, "StationText", f["origin"]["name"])
    add(station, "Code", f["origin"]["code"])
    goods_node(root, n)
    made = add(add(root, "MadeOut"), "CIM")
    add(made, "Place", n.terms["place"])
    add(made, "Date", n.issued)
    point = add(add(root, "ReconsignmentPoint"), "Shared")
    add(point, "StationText", f["boundary"]["name"])
    add(point, "ReconsignmentDate", t["conversion"])
    charges(root, a)
    consignment = add(add(root, "ConsignmentNumber"), "Shared")
    add(consignment, "StationCode", f["origin"]["code"])
    add(consignment, "ConsignmentNumber", n.reference)
    add(consignment, "CountryCode", t["origin_uic"])
    # The misspelling is the literal name in the published edition.
    add(add(add(root, "GrossMassConsignment"), "Shared"), "GrossMassConsignmemt", amount_text(kg))
    return root


def contact(body, d):
    parent = body.find("Customers/" + d["party"] + "/Shared")
    key = d["field"]
    current = parent.find(key)
    if current is not None:
        ensure(current.text != d["value"], "更正内容与现有内容一致。")
        current.text = d["value"]
    else:
        order = (
            "Name",
            "City",
            "PostalCode",
            "Street",
            "Streetnumber",
            "CountryCode",
            "CountrySubentity",
            "PhoneNumber",
            "FaxNumber",
            "eMail",
            "AdditionalInformation",
            "CustomerCode",
        )
        before = next(
            (i for i, child in enumerate(parent) if order.index(child.tag) > order.index(key)),
            len(parent),
        )
        elem = ET.Element(key)
        elem.text = d["value"]
        parent.insert(before, elem)


def make(a, kind, d, at, previous=None):
    try:
        root = ET.Element(schema.ROOT)
        h = add(root, "InterchangeHeader")
        for key, v in [
            ("InterchangeID", d["identifier"]),
            ("SenderIdentification", a.local),
            ("ReceiverIdentification", a.remote),
            ("MsgPreparationDatetime", iso(at)),
            ("xsdVersion", schema.EDITION),
        ]:
            add(h, key, v)
        if a.usage == "T":
            add(h, "TestIndicator", "1")
        message = add(root, "ECNs")
        loc = add(message, "LOC")
        edition = max(a.edition, 0) + int(kind == "INFE")
        for name, item in [
            ("SendingCarrier", a.own),
            ("ReceivingCarrier", a.other),
            ("MessageReferenceNumber", d["reference"]),
            ("MessageType", kind),
            ("ECNPreparationDatetime", iso(at)),
            ("DossierNumber", a.dossier),
            ("ECNVersionNumber", edition),
            ("TypeOfConsignment", "WLT"),
            ("DirectionOfTraffic", DIRECTION[a.note.terms["transition"]]),
        ]:
            add(loc, name, item)
        if previous:
            packet = schema.inspect(previous.original)
            body = packet.find("ECNs/ECNConsignment")
            changes = packet.find("ECNs/LOC/ChangeLogs")
            if changes is not None:
                loc.append(changes)
        else:
            body = content(a)
            changes = None
        if kind == "INFE":
            contact(body, d)
            if changes is None:
                changes = add(loc, "ChangeLogs")
            ET.SubElement(
                changes,
                "ChangeLog",
                CarrierCode=a.own,
                DateTime=iso(at),
                NumberOfModifiedVersion=str(edition),
            )
        add(loc, "PaperlessTransport", "true")
        message.append(body)
        return ET.tostring(root, encoding="utf-8", pretty_print=True, xml_declaration=True).decode()
    except (ValueError, TypeError) as exc:
        raise ValidationError("请核对共同运单字段和字符。") from exc


def pair(a, inbound):
    return (a.remote, a.local, a.other, a.own) if inbound else (a.local, a.remote, a.own, a.other)


def compare(a, body):
    expected = content(a)
    model = flatten(expected)
    rows = flatten(body)
    values = {key: v for key, label, v in rows}
    missing = []
    for path, key, value in model:
        got = values.get(path)
        if got is None:
            missing.append(path)
            continue
        if key in ("GrossMass", "GrossMassConsignmemt", "ChargeableMass"):
            same = Decimal(got) == Decimal(value)
        elif key == "ReconsignmentDate":
            same = timestamp(got) == timestamp(value)
        else:
            same = got == value
        if not same:
            missing.append(path)
    ensure(not missing, "与已核运单或约定不符 · " + "、".join(missing[:4]))
    for key in ("Wagon1", "Wagon2", "Good", "ChargingSection", "PackageIdentification"):
        ensure(
            len(body.findall(".//" + key)) == len(expected.findall(".//" + key)),
            "车货或计费段数量不符。",
        )
    ensure(
        body.find(".//UTI") is None and body.find(".//RIDSMGSAppendix2") is None,
        "请核实装载类型与专项资料。",
    )
    return rows, dict(
        segments=len(rows),
        additional=len(rows) - len(model),
        gross=body.findtext("GrossMassConsignment/Shared/GrossMassConsignmemt"),
        wagons=[v.text for v in body.findall(".//WagonNumber")],
        items=len(body.findall(".//Good")),
    )


def inspect(a, raw, inbound, received):
    root = schema.inspect(raw)
    ensure(len(root.findall("ECNs")) == 1, "本约定每个交换信封一份共同运单。")
    header = root.find("InterchangeHeader")
    loc = root.find("ECNs/LOC")
    kind = loc.findtext("MessageType")
    ensure(kind in TYPES, "此类消息需另行核实授权。")
    ensure(header.findtext("xsdVersion") == schema.EDITION, "请核对 ECN 报文版本。")
    ensure((header.findtext("TestIndicator") == "1") == (a.usage == "T"), "测试标记不符。")
    actual = (
        header.findtext("SenderIdentification"),
        header.findtext("ReceiverIdentification"),
        loc.findtext("SendingCarrier"),
        loc.findtext("ReceivingCarrier"),
    )
    ensure(actual == pair(a, inbound), "系统或收发企业代码不符。")
    ensure(
        loc.findtext("DirectionOfTraffic") == DIRECTION[a.note.terms["transition"]]
        and loc.findtext("TypeOfConsignment") == "WLT"
        and loc.findtext("PaperlessTransport") in ("true", "1"),
        "方向、装载类型或无纸化约定不符。",
    )
    ensure(loc.findtext("DossierNumber") == a.dossier, "业务档号不符。")
    prepared = timestamp(header.findtext("MsgPreparationDatetime"))
    created = timestamp(loc.findtext("ECNPreparationDatetime"))
    ensure(a.note.accepted_at <= created <= prepared <= received, "报文时间超出有效区间。")
    ensure(not a.last_at or created >= a.last_at, "收到的文件早于上次交接，请核实顺序。")
    identifier = header.findtext("InterchangeID")
    reference = loc.findtext("MessageReferenceNumber")
    ensure(
        re.fullmatch("[1-9][0-9]{0,12}", identifier)
        and len(reference) <= 18
        and reference == reference.strip()
        and reference,
        "请核对交换号与消息引用。",
    )
    rows, facts = compare(a, root.find("ECNs/ECNConsignment"))
    changes = [dict(x.attrib) for x in loc.findall("ChangeLogs/ChangeLog")]
    ensure(re.fullmatch("[0-9]{1,3}", loc.findtext("ECNVersionNumber")), "请核对版本号。")
    edition = int(loc.findtext("ECNVersionNumber"))
    ensure(len(changes) == edition, "本约定须按版本保留逐次变更记录。")
    start = a.note.accepted_at
    for i, entry in enumerate(changes, 1):
        at = timestamp(entry["DateTime"])
        ensure(
            entry["NumberOfModifiedVersion"] == str(i) and start <= at <= created,
            "更正序号或时间不符。",
        )
        start = at
    facts.update(created=iso(created), changes=changes)
    return dict(
        usage=a.usage,
        sender=actual[0],
        identifier=identifier,
        reference=reference,
        prepared=prepared,
        edition=edition,
        message=kind,
        payload=canonical_digest(rows),
        facts=facts,
    )
