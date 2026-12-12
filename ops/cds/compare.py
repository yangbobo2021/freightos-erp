# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A schema-valid declaration can still be a different transaction."""

from decimal import Decimal, InvalidOperation

from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from . import schemas
from .declaration import basis
from .schemas import child, nodes, read


def equal(a, b, key):
    ensure(a == b, key + " · 与核准底稿不一致。")


def amount(source, key, expected, *, unit="", currency=""):
    n = child(source, key)
    try:
        x = Decimal((n.text or "").strip())
        ensure(x.is_finite() and x == Decimal(expected), key + " · 金额、件数或重量不一致。")
    except (ValueError, InvalidOperation) as exc:
        raise ValidationError(key + " · 数值格式不符。") from exc
    if currency:
        equal(n.get("currencyID"), currency, key + " · 币种")
    if unit:
        equal(n.get("unitCode", unit), unit, key + " · 单位")


def compare_line(node, row):
    x = row["item"]
    product = child(node, "Commodity")
    equal(read(product, "Description"), x["description"], "品名")
    classes = [
        (read(c, "IdentificationTypeCode"), read(c, "ID")) for c in nodes(product, "Classification")
    ]
    primary = [code for k, code in classes if k == "TSP"]
    extensions = [code for k, code in classes if k == "TRC"]
    equal(primary, [x["code"][:8]], "归类编码")
    equal(extensions, [x["code"][8:]] if len(x["code"]) > 8 else [], "归类细分码")
    amount(product, "GoodsMeasure/GrossMassMeasure", x["gross"], unit="KGM")
    amount(product, "GoodsMeasure/NetNetWeightMeasure", x["net"], unit="KGM")
    amount(product, "InvoiceLine/ItemChargeAmount", x["price"], currency=row["currency"])
    amount(node, "Packaging/QuantityQuantity", x["packages"])
    origins = [
        read(origin, "CountryCode")
        for origin in nodes(node, "Origin")
        if read(origin, "TypeCode", False) == "1"
    ]
    equal(origins, [x["origin"]], "原产地")
    procedures = [
        (read(g, "CurrentCode"), read(g, "PreviousCode", False))
        for g in nodes(node, "GovernmentProcedure")
    ]
    equal(
        procedures,
        [(row["procedure"][:2], row["procedure"][2:])] + [(c, "") for c in row["more"]],
        "程序码",
    )
    docs = [
        (read(d, "CategoryCode", False) + read(d, "TypeCode", False), read(d, "ID", False))
        for d in nodes(node, "AdditionalDocument")
    ]
    for code, reference in row["docs"]:
        ensure((code, reference) in docs, "缺少核准的单证参考 " + code + "。")


def compare(tree, e, h, goods):
    ensure(tree.tag == "{" + schemas.META + "}MetaData", "请核对 CDS 元数据。")
    equal(read(tree, "WCOTypeName"), "DEC", "报文类型")
    equal(read(tree, "ResponsibleCountryCode"), "GB", "申报法域")
    equal(read(tree, "ResponsibleAgencyName"), "HMRC", "主管机构")
    d = child(tree, "Declaration")
    ensure(
        d.tag == "{" + schemas.DEC + "}Declaration" and not nodes(tree, "Response"),
        "请选择初次申报 XML。",
    )
    equal(read(d, "FunctionCode"), "9", "初次申报标识")
    equal(read(d, "FunctionalReferenceID"), h["LRN"], "LRN")
    equal(read(d, "TypeCode"), h["DECL"] + h["ADDITIONAL"], "申报类别")
    amount(d, "GoodsItemQuantity", len(goods))
    amount(d, "TotalPackageQuantity", sum(g["item"]["packages"] for g in goods))
    gross = sum(Decimal(g["item"]["gross"]) for g in goods)
    amount(d, "TotalGrossMassMeasure", gross, unit="KGM")
    currencies = {g["currency"] for g in goods}
    if len(currencies) == 1:
        amount(
            d,
            "InvoiceAmount",
            sum(Decimal(g["item"]["price"]) for g in goods),
            currency=goods[0]["currency"],
        )
    else:
        ensure(not nodes(d, "InvoiceAmount"), "多币别合计须转当地专项核验。")
    equal(read(d, "Declarant/ID"), h["FILER"], "申报人")
    path = "GoodsShipment/Importer/ID" if e["flow"] == "import" else "Exporter/ID"
    equal(read(d, path), h["PARTY"], "进出口商")
    ship = child(d, "GoodsShipment")
    equal(read(ship, "Consignment/GoodsLocation/Name"), h["LOCATION"], "货物地点")
    equal(read(ship, "TradeTerms/ConditionCode"), e["header"]["incoterm"], "成交条款")
    equal(read(ship, "TradeTerms/LocationName"), e["header"]["named_place"], "指定地点")
    items = nodes(ship, "GovernmentAgencyGoodsItem")
    equal(len(items), len(goods), "商品行数")
    findings = []
    for n, (node, g) in enumerate(zip(items, goods, strict=True), 1):
        try:
            equal(read(node, "SequenceNumeric"), str(n), "申报顺序")
            compare_line(node, g)
        except ValidationError as exc:
            findings.append(f"{g['reference']} / {g['item']['position']} · {exc.detail[0]}")
    if findings:
        raise ValidationError(findings[:30])
    return dict(
        lrn=h["LRN"],
        type_code=h["DECL"] + h["ADDITIONAL"],
        declarant=h["FILER"],
        trader=h["PARTY"],
        items=len(items),
        currency=sorted(currencies),
        gross=str(gross),
    )


def check(f, xml, version):
    e, h, goods = basis(f)
    tree = schemas.parse(xml)
    schemas.validate(tree, version)
    return compare(tree, e, h, goods)
