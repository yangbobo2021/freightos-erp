# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Draft an initial import/export XML for professional completion. Never infer a missing code."""

import re
from decimal import Decimal

from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import amount_text, ensure
from ..borders import handoff
from .schemas import DEC, META


def basis(f):
    ensure(f.entry.jurisdiction == "GB" and f.state == "approved", "请先独立复核英国申报交接。")
    handoff.verify(f)
    e = f.revision.payload
    h = f.payload["local"]["header"]
    ensure(
        all(h.get(k) for k in ("LRN", "DECL", "ADDITIONAL", "LOCATION", "FILER", "PARTY")),
        "请按英国规则配置 LRN、申报类别、地点和双方标识。",
    )
    ensure(
        h["PARTY"] == e["header"]["party_id_code"]
        and h["FILER"] == e["header"]["declarant_id_code"],
        "地区登记号与底稿不符。",
    )
    ensure(
        h["DECL"] in (("IM", "CO") if e["flow"] == "import" else ("EX", "CO"))
        and len(h["ADDITIONAL"]) == 1,
        "请核对进出口方向及申报类别。",
    )
    ensure(not e["previous_reference"], "已受理申报请使用获准的更正渠道。")
    goods = []
    for inv in e["invoices"]:
        for x in inv["items"]:
            local = f.payload["local"]["goods"].get(str(x["id"]), {})
            procedure = local.get("PROCEDURE") or x["procedure"] or e["header"]["procedure"]
            ensure(re.fullmatch("[0-9]{4}", procedure), "请核实本次和前次程序码。")
            ensure(
                procedure == (x["procedure"] or e["header"]["procedure"]),
                "本地程序与核准底稿不一致。",
            )
            ensure(re.fullmatch("[0-9]{8}([0-9]{2})?", x["code"]), "请核对适用的本地商品编码。")
            more = re.split(r"[, /]+", local.get("EXTRA", ""))
            ensure(all(re.fullmatch("[A-Z0-9]{3}", v) for v in more), "附加程序请按三位代码录入。")
            docs = []
            for doc in re.split("[;；]", local.get("DOCS", "")):
                parts = doc.strip().split(maxsplit=1)
                ensure(
                    len(parts) == 2 and re.fullmatch("[A-Z0-9]{4}", parts[0]),
                    "单证请填四位代码、空格与实际参考号，多份用分号分隔。",
                )
                docs.append(parts)
            goods.append(
                dict(
                    item=x,
                    procedure=procedure,
                    more=more,
                    docs=docs,
                    currency=inv["currency"],
                    reference=inv["reference"],
                )
            )
    ensure(1 <= len(goods) <= 999, "请核对申报项数。")
    return e, h, goods


def add(node, tag, value=None, **attrs):
    part = ET.SubElement(node, ET.QName(DEC, tag), **attrs)
    if value is not None:
        part.text = str(value)
    return part


def item(shipment, n, row):
    x = row["item"]
    node = add(shipment, "GovernmentAgencyGoodsItem")
    add(node, "SequenceNumeric", n)
    for code, reference in row["docs"]:
        doc = add(node, "AdditionalDocument")
        add(doc, "CategoryCode", code[0])
        add(doc, "ID", reference)
        add(doc, "TypeCode", code[1:])
    product = add(node, "Commodity")
    add(product, "Description", x["description"])
    for kind, value in [("TSP", x["code"][:8]), ("TRC", x["code"][8:])]:
        if value:
            classifier = add(product, "Classification")
            add(classifier, "ID", value)
            add(classifier, "IdentificationTypeCode", kind)
    measures = add(product, "GoodsMeasure")
    add(measures, "GrossMassMeasure", x["gross"])
    add(measures, "NetNetWeightMeasure", x["net"])
    add(add(product, "InvoiceLine"), "ItemChargeAmount", x["price"], currencyID=row["currency"])
    procedure = add(node, "GovernmentProcedure")
    add(procedure, "CurrentCode", row["procedure"][:2])
    add(procedure, "PreviousCode", row["procedure"][2:])
    for extra in row["more"]:
        add(add(node, "GovernmentProcedure"), "CurrentCode", extra)
    origin = add(node, "Origin")
    add(origin, "CountryCode", x["origin"])
    add(origin, "TypeCode", "1")
    packing = add(node, "Packaging")
    add(packing, "SequenceNumeric", 1)
    add(packing, "QuantityQuantity", x["packages"])
    if re.fullmatch("[A-Z0-9]{2}", x["package_type"]):
        add(packing, "TypeCode", x["package_type"])


def build(e, h, goods):
    root = ET.Element(ET.QName(META, "MetaData"), nsmap={"md": META, None: DEC})
    for tag, value in (
        ("WCODataModelVersionCode", "3.6"),
        ("WCOTypeName", "DEC"),
        ("ResponsibleCountryCode", "GB"),
        ("ResponsibleAgencyName", "HMRC"),
        ("AgencyAssignedCustomizationVersionCode", "v2.1"),
    ):
        ET.SubElement(root, ET.QName(META, tag)).text = value
    d = add(root, "Declaration")
    add(d, "FunctionCode", "9")
    add(d, "FunctionalReferenceID", h["LRN"])
    add(d, "TypeCode", h["DECL"] + h["ADDITIONAL"])
    add(d, "GoodsItemQuantity", len(goods))
    currencies = {g["currency"] for g in goods}
    if len(currencies) == 1:
        add(
            d,
            "InvoiceAmount",
            amount_text(sum(Decimal(g["item"]["price"]) for g in goods)),
            currencyID=goods[0]["currency"],
        )
    add(d, "TotalGrossMassMeasure", amount_text(sum(Decimal(g["item"]["gross"]) for g in goods)))
    add(d, "TotalPackageQuantity", sum(g["item"]["packages"] for g in goods))
    add(add(d, "Declarant"), "ID", h["FILER"])
    if e["flow"] == "export":
        add(add(d, "Exporter"), "ID", h["PARTY"])
    shipment = add(d, "GoodsShipment")
    add(add(add(shipment, "Consignment"), "GoodsLocation"), "Name", h["LOCATION"])
    for n, g in enumerate(goods, 1):
        item(shipment, n, g)
    if e["flow"] == "import":
        add(add(shipment, "Importer"), "ID", h["PARTY"])
    terms = add(shipment, "TradeTerms")
    add(terms, "ConditionCode", e["header"]["incoterm"])
    add(terms, "LocationName", e["header"]["named_place"])
    return ET.tostring(root, pretty_print=True, encoding="UTF-8", xml_declaration=True).decode()


def draft(f):
    data = basis(f)
    try:
        return build(*data)
    except ValueError as exc:
        raise ValidationError("请核实底稿，移除 XML 不支持的文字或控制符。") from exc
