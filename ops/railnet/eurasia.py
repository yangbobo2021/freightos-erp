# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Bilateral field mapping aligned to the 2022 rail document examples on UN TTC.

This is an application profile. The receipt wrapper is explicitly local.
No digital signature, platform registration or legal effect is inferred.
"""

import re
from collections import Counter, defaultdict
from datetime import date

from django.utils import timezone
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from ..cds.schemas import parse

ROOTS = {"smgs": "SMGSConsignmentNote", "cim": "CIM", "joint": "CIM-SMGSConsignmentNote"}
RECEIPT = "urn:portfold:rail:receipt:1"
MAX = 12000


def add(parent, tag, value=None):
    node = ET.SubElement(parent, tag)
    if value is not None:
        node.text = str(value)
    return node


def route(n, authority):
    current = n.facts["origin"]["key"]
    path = []
    rows = authority["services"]
    legs = n.facts["services"]
    ensure(len(rows) == len(legs), "请按原承运段顺序登记每段的运营代码。")
    stations = {s["key"]: s for s in n.facts["route"]}
    spans = {
        h.seq: h
        for h in n.plan.hops.filter(seq__range=(n.first, n.last)).select_related("first", "last")
    }
    for data, leg in zip(rows, legs, strict=True):
        ensure(data["seq"] == leg["seq"], "请核实原配载段序。")
        hop = spans[leg["seq"]]
        a, b = hop.first.station_id, hop.last.station_id
        ensure(a == current and a in stations and b in stations, "站序或换乘已变。")
        path.append((stations[a], stations[b], data))
        current = b
    return path


def parties(root, n, origin, end, terms, authority):
    f = n.facts
    p = n.profile
    sender = add(root, "Consignor")
    add(sender, "CustomerName", f["shipper"])
    add(add(sender, "ConsignorAdress"), "Street", terms["consignor_address"])
    remark = [terms["attachments_statement"], terms.get("special"), terms.get("cover")]
    if f["prior"]:
        remark.append("PRIOR " + f["prior"])
    if p == "joint":
        remark.extend([terms["transition"], terms["participants"]])
    if p != "cim":
        remark.extend([terms["border"], terms["provider"], terms["language"]])
    add(sender, "ConsignorRemarks", " / ".join(x for x in remark if x))
    if p == "smgs":
        add(sender, "DeclarationText", terms["terms"])
    else:
        add(add(sender, "ConsignorDeclarations"), "DeclarationText", terms["clause"])
    for record in terms["attachments"]:
        doc = add(root, "AttachedDocuments")
        add(doc, "Text", record["label"] + " / " + record["reference"] + " / " + record["held_by"])
    commercial = add(root, "CommercialSpecification")
    for start, finish, data in route(n, authority):
        carrier = add(commercial, "AuthorizedCarriers")
        add(carrier, "CarrierCode", data["code"])
        add(carrier, "CarrierAbbreviation", data["abbreviation"])
        add(carrier, "CodeOfPayer", data["payer"])
        section = add(carrier, "ContractualCarrier")
        add(section, "ContractualCarrierCode", authority["issuer_code"])
        for tag, station in [("CarriersSectionStart", start), ("CarriersSectionEnd", finish)]:
            point = add(section, tag)
            add(point, "CountryCode", station["place"][:2])
            add(point, "StationCode", station["code"])
            add(point, "StationName", station["name"])
    if p != "smgs":
        add(commercial, "OtherSpecialConditions", terms["terms"] + " / " + terms["payment"])
    receiver = add(root, "Consignee")
    add(receiver, "ConsigneeName", f["consignee"])
    add(add(receiver, "ConsigneeAdress"), "Street", terms["consignee_address"])
    station = add(receiver, "DeliveryPoint")
    add(station, "StationCode", end["code"])
    add(station, "StationText", end["name"])
    add(station, "CountryCode", end["place"][:2])


def cargo(root, n):
    f = n.facts
    wagons = {}
    boxes = {}
    seals = defaultdict(set)
    for w in f["wagons"]:
        wagons.setdefault(w["identity"], w)
        if w["container"]:
            boxes.setdefault(w["container"], w)
            if w["seal"]:
                seals[w["mark"]].add(w["seal"])
    sealed = set()
    for g in f["cargo"]:
        item = add(root, "Goods")
        add(item, "Marks", g["mark"])
        add(item, "GoodName", g["goods"])
        code = n.terms["codes"].get(str(g["part"]))
        if code:
            add(item, "NHMCode", code)
        add(item, "NumberOfCargoItems", g["pieces"])
        add(item, "GrossMass", g["kg"])
        if n.profile == "smgs":
            add(item, "MassDeterminingMethod", n.terms["weight_method"])
        packing = add(item, "Packing")
        add(packing, "NatureOfPacking", g["packing"])
        add(packing, "NumberOfPackages", g["pieces"])
        if g["mark"] in seals and g["mark"] not in sealed:
            marks = add(item, "Seals")
            add(marks, "NumberOfSeals", len(seals[g["mark"]]))
            for value in sorted(seals[g["mark"]]):
                add(marks, "SealsDescription", value)
            sealed.add(g["mark"])
    for w in wagons.values():
        car = add(root, "Wagon")
        add(car, "WagonNumber", w["vehicle"])
        add(car, "WagonType", w["model"])
        if n.profile != "cim":
            add(car, "WagonOwnerName", w["owner"])
        add(car, "LoadLimit", w["payload"])
    for token, w in boxes.items():
        ensure(re.fullmatch(r"[A-Z]{4}[0-9]{7}", token), "请按约定核对箱号及箱位。")
        box = add(root, "UTI")
        add(box, "UTIType", w["size"])
        add(box, "Prefix", token[:4])
        add(box, "Number", token[4:10])
        add(box, "Checkdigit", token[-1])


def generate(n, authority):
    f = n.facts
    t = n.terms
    root = ET.Element(ROOTS[n.profile])
    contract = t.get("contracted") or authority.get("contracted")
    ensure(
        contract and date.fromisoformat(contract) <= timezone.localdate(),
        "请核对已签订运输合同的日期。",
    )
    add(root, "ConsignmentNumber", n.reference)
    add(root, "CarriageContractDate", contract)
    if n.profile != "smgs":
        made = add(root, "ConsignmentRegistration")
        add(made, "Place", t["place"])
        add(made, "Date", n.issued)
    if n.profile == "joint":
        point = add(root, "ReconsignmentPoint")
        add(point, "StationText", f["boundary"]["name"])
        add(point, "StationCode", f["boundary"]["code"])
    start = f["origin"]
    origin = add(root, "AcceptancePoint")
    add(origin, "PointCode", start["code"])
    if n.profile == "smgs":
        add(origin, "AcceptancePointStation", start["name"])
    else:
        add(origin, "AcceptancePointCountry", start["place"][:2])
    add(origin, "AcceptancePointDate", n.takeover)
    parties(root, n, start, f["destination"], t, authority)
    cargo(root, n)
    return root


def flatten(root):
    out = []

    def traverse(node, path, depth):
        ensure(depth <= 12 and len(out) < MAX, "交换明细超出本约定的核对范围。")
        ensure(
            not node.attrib and not (node.tail or "").strip() and len(node.tag) < 100,
            "交换字段存在表外属性、过长标记或混合内容。",
        )
        value = (node.text or "").strip()
        if not len(node):
            ensure(len(value) <= 2000, "交换字段过长。")
            out.append([path, node.tag, value])
            return
        ensure(not value, "分组内请仅使用已约定字段。")
        indexed = Counter()
        for child in node:
            indexed[child.tag] += 1
            traverse(child, path + "/" + child.tag + "[" + str(indexed[child.tag]) + "]", depth + 1)

    traverse(root, root.tag, 1)
    return out


def prepare(n, authority):
    try:
        root = generate(n, authority)
        rows = flatten(root)
        output = ET.tostring(root, encoding="utf-8", pretty_print=True, xml_declaration=True)
        ensure(len(output) <= 1_800_000, "请缩小本次交接范围。")
        return rows, output
    except (ValueError, TypeError) as exc:
        raise ValidationError("不能转成此约定的 XML，请核实来源字符及字段。") from exc


def receipt(root, checksum, reference):
    doc = ET.Element(ET.QName(RECEIPT, "Receipt"), nsmap={"pf": RECEIPT})
    add(doc, ET.QName(RECEIPT, "Reference"), reference)
    add(doc, ET.QName(RECEIPT, "SourceSHA256"), checksum)
    doc.append(root)
    return ET.tostring(doc, encoding="utf-8", pretty_print=True, xml_declaration=True)


def read(data, transfer, reference):
    doc = parse(data)
    ensure(
        doc.tag == "{" + RECEIPT + "}Receipt"
        and not doc.attrib
        and not (doc.text or "").strip()
        and [i.tag for i in doc]
        == [
            "{" + RECEIPT + "}Reference",
            "{" + RECEIPT + "}SourceSHA256",
            ROOTS[transfer.note.profile],
        ],
        "请使用约定的联运回件外层与原运单类型。",
    )
    for node, value in zip(list(doc)[:2], (reference, transfer.checksum), strict=True):
        ensure(
            not len(node)
            and not node.attrib
            and not (node.tail or "").strip()
            and node.text == value,
            "原交接文件摘要或平台回件号不符。",
        )
    return {key: [name, value] for key, name, value in flatten(doc[2])}
