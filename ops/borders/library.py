# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Original review prompts by market. No sample activates a filing rule or connection."""

from .references import PUBLISHERS

EU = frozenset(
    "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split()
)


def field(
    key, title, source="", *, line=False, kind="code", length=60, required="always", allowed=""
):
    zh, en = title.split("|")
    return dict(
        key=key,
        zh=zh,
        en=en,
        scope="item" if line else "header",
        condition=required,
        kind=kind,
        length=length,
        source=source,
        allowed=allowed,
    )


def item(key, title, source="", **kwargs):
    return field(key, title, source, line=True, **kwargs)


def optional(key, title, source="", **kwargs):
    return field(key, title, source, required="optional", **kwargs)


def row(reference, name, registration, operator, extra=(), extra_items=(), digits=0):
    return dict(
        authority=name,
        source="  ".join(PUBLISHERS[reference]),
        fields=[
            field("PARTY", registration, "party_id_code"),
            field("FILER", operator, "declarant_id_code"),
            *extra,
            *extra_items,
        ],
        code_digits=digits,
    )


def template(country, flow):
    imp = flow == "import"
    local = field("LOCATION", "当地货物地点|Local goods location", "history")
    procedure = item("PROCEDURE", "商品程序|Item procedure", "procedure")
    category = field("FORM", "当地申报类别|Local declaration type", "history")
    permit = item("LICENSE", "许可编号|Permit reference", "permit", required="permit")
    agency = "申报代理注册号|Agent registration"
    if country == "CN":
        return row(
            country,
            "中国国际贸易单一窗口 · 货物申报",
            "境内收货人代码|Domestic consignee ID"
            if imp
            else "境内发货人代码|Domestic consignor ID",
            "申报单位代码|Declarant identifier",
            [
                field(
                    "GATE", "进境关别|Entry customs" if imp else "出境关别|Exit customs", "office"
                ),
                field("TRADE", "监管方式|Supervision mode", "procedure"),
                field("LEVY", "征免性质|Levy category", "history"),
                field("PARTNER", "贸易国或地区|Trading country", kind="country"),
                optional("CONTRACT", "合同协议号|Contract reference"),
            ],
            [
                item(
                    "PLACE",
                    "境内目的地|Domestic destination" if imp else "境内货源地|Domestic source",
                    "history",
                ),
                item(
                    "SPECS", "规格型号及要素|Specifications and attributes", kind="text", length=240
                ),
                item("LEGAL_QTY", "法定第一数量|First statutory quantity", kind="quantity"),
                item("LEGAL_UNIT", "法定第一单位|First statutory unit", "history"),
                item("TAX", "征免方式|Levy treatment", "history"),
                permit,
            ],
        )
    if country == "GB":
        return row(
            country,
            "HMRC · CDS",
            "进出口商 EORI 或适用标识|Trader EORI or other ID",
            "申报人 EORI|Declarant EORI",
            [
                field("LRN", "本地唯一编号 LRN|Local Reference Number", "entry", length=22),
                field("DECL", "申报类别 DE 1/1|Declaration type DE 1/1", "history", length=2),
                field(
                    "ADDITIONAL", "附加申报类别 DE 1/2|Additional type DE 1/2", "history", length=1
                ),
                local,
                optional("UCR", "托运唯一编号|Unique consignment reference"),
            ],
            [
                procedure,
                item("EXTRA", "附加程序 DE 1/11|Additional procedure DE 1/11", "additional"),
                item(
                    "DOCS", "单证代码及索引|Document codes and references", kind="text", length=180
                ),
                item(
                    "PREF", "优惠 DE 4/17|Preference DE 4/17", "preference", required="preference"
                ),
            ],
        )
    if country in EU:
        return row(
            "EU",
            country + " · " + ("National import / EUCDM" if imp else "AES / national export"),
            "贸易商 EORI 或适用标识|Trader EORI or other ID",
            "申报人 EORI|Declarant EORI",
            [
                category,
                field("LRN", "本地编号|Local reference", "entry"),
                local,
                field("GATE", "入境海关|Entry office" if imp else "出境海关|Exit office"),
                optional("NATIONAL", "成员国补充项|National supplements", kind="text", length=240),
            ],
            [
                procedure,
                item("EXTRA", "附加程序|Additional procedure", "additional", required="optional"),
                item("DOCS", "支持单证|Supporting documents", kind="text", length=180),
                permit,
            ],
        )
    if country == "US":
        if imp:
            return row(
                country,
                "CBP · ACE / ABI",
                "进口商编号|Importer of record number",
                "申报方代码|Filer code",
                [
                    field("ENTRY_TYPE", "报关类型|Entry type", "procedure"),
                    field("PORT", "申报口岸|Entry port", "office"),
                    optional("BOND", "担保资料|Bond details"),
                    local,
                ],
                [
                    item("MAKER", "生产商标识|Manufacturer reference", "history"),
                    item(
                        "PROGRAM",
                        "优惠项目|Preference program",
                        "preference",
                        required="preference",
                    ),
                    item(
                        "PGA",
                        "相关部门资料|Partner agency details",
                        required="optional",
                        kind="text",
                    ),
                    permit,
                ],
            )
        return row(
            country,
            "US Census · AES / EEI",
            "美国主要利益方标识|USPPI identifier",
            "申报人标识|Filer ID",
            [
                field("SRN", "运输参考|Shipment reference", "entry"),
                field("PORT", "出口口岸|Port of export", "office"),
                field("ULTIMATE", "最终收货人|Ultimate consignee", kind="text", length=180),
                field("ROUTED", "是否委托出口|Routed transaction", allowed="Y,N"),
            ],
            [
                item("ORIGIN", "本国产或外国产标记|Domestic or foreign", "history"),
                item("EXPORT_CODE", "出口信息代码|Export information code", "history"),
                permit,
            ],
        )
    if country == "CA":
        if imp:
            return row(
                country,
                "CBSA · release / CARM CAD",
                "企业项目账号 BN/RM|Importer program account",
                "报关行或申报人编号|Broker or filer identifier",
                [
                    field("CONTROL", "货物控制编号|Cargo control number"),
                    field("RELEASE", "放行机构|Release office", "office"),
                    field("ACCOUNT", "核算类别|Accounting type", "history"),
                    local,
                ],
                [
                    item("TREATMENT", "关税待遇|Tariff treatment", "history"),
                    item("PLACE", "直接装运地|Place of direct shipment"),
                    permit,
                ],
            )
        return row(
            country,
            "CBSA · CERS",
            "出口企业 BN/RM|Exporter program account",
            "申报服务商编号|Reporting service ID",
            [
                field("EXIT", "离境口岸|Exit office", "office"),
                field("CARRIER", "运输方代码|Carrier code"),
                category,
            ],
            [permit],
        )
    if country == "AU":
        return row(
            country,
            "ABF · ICS / " + ("N10" if imp else "Export declaration"),
            "货主 ABN 或主体号|Owner ABN or client ID",
            "经办主体号|Reporting client ID",
            [
                field("REF", "货主参考号|Owner reference", "entry"),
                local,
                field("PORT", "卸货港|Port of discharge" if imp else "装货港|Port of loading"),
                category,
            ],
            [item("STAT", "统计码|Statistical code", "history", required="optional"), permit],
        )
    if country == "NZ":
        return row(
            country,
            "NZ Customs · TSW",
            "客户代码|Client code",
            "申报员代码|Declarant code",
            [
                local,
                field("SUPPLIER", "供应商代码或识别|Supplier identity", "history")
                if imp
                else field("PORT", "装运港|Loading port"),
                category,
            ],
            [item("STAT", "统计单位|Statistical unit", "history"), permit],
        )
    if country == "SG":
        return row(
            country,
            "Singapore Customs · TradeNet",
            "贸易商 UEN|Trader UEN",
            "申报代理编号|Declaring agent ID",
            [
                field("PERMIT", "准证类型|Permit type", "history"),
                field("RELEASE", "放货地点|Place of release"),
                field("RECEIPT", "收货地点|Place of receipt"),
            ],
            [
                item(
                    "CA",
                    "主管部门产品代码|Competent authority product code",
                    "history",
                    required="optional",
                ),
                permit,
            ],
        )
    if country == "JP":
        return row(
            country,
            "Japan Customs · NACCS",
            "进出口商识别|Trader code",
            agency,
            [
                local,
                field("PORT", "卸货港|Port of discharge" if imp else "装运港|Port of loading"),
                field("VEHICLE", "船舶或航班标识|Vessel or flight", kind="text"),
            ],
            [item("STAT", "统计细号|Statistical suffix", "history", required="optional"), permit],
        )
    if country == "KR":
        return row(
            country,
            "KCS · UNI-PASS",
            "通关主体识别|Customs clearance code",
            agency,
            [category, local, field("BL", "运单编号|Bill number", "transport")],
            [item("PURPOSE", "用途|Intended use", kind="text"), permit],
        )
    if country == "IN":
        return row(
            country,
            "ICEGATE · " + ("Bill of Entry" if imp else "Shipping Bill"),
            "贸易商 IEC|Trader IEC",
            agency,
            [
                field("PORT", "口岸代码|Port code", "office"),
                category,
                optional("GST", "适用 GSTIN|GSTIN if applicable", "history"),
            ],
            [
                item("SCHEME", "方案或通知|Scheme or notification", "history", required="optional"),
                item("ATTACH", "随附单证索引|Supporting document references", kind="text"),
                permit,
            ],
        )
    if country == "BR":
        return row(
            country,
            "Siscomex · " + ("DI / Duimp" if imp else "DU-E"),
            "主体税务标识|Trader tax ID",
            agency,
            [local, category, optional("FISCAL", "税务发票索引|Fiscal invoice references")],
            [
                item(
                    "PRODUCT",
                    "商品目录索引|Product catalog reference",
                    "history",
                    required="optional",
                ),
                item("LPCO", "LPCO 单据|LPCO reference", required="optional"),
                permit,
            ],
        )
    if country == "MX":
        return row(
            country,
            "Pedimento / VUCEM",
            "贸易商 RFC|Trader RFC",
            "代理许可|Agent authorization",
            [
                field("ADUANA", "海关及分区|Customs and section", "office"),
                field("KEY", "申报键码|Pedimento key", "procedure"),
                optional("COVE", "电子价值凭证|Electronic value reference"),
            ],
            [
                item(
                    "NICO",
                    "商业识别码|Commercial identification number",
                    "history",
                    required="optional",
                ),
                permit,
            ],
        )
    if country == "ZA":
        return row(
            country,
            "SARS · goods declaration",
            "海关客户编号|Customs client number",
            agency,
            [category, field("OFFICE", "申报机构|Office of entry", "office"), local],
            [procedure, permit],
        )
    if country == "AE":
        return row(
            country,
            "Dubai Customs · Mirsal 2",
            "迪拜海关客户代码|Dubai Customs client code",
            agency,
            [
                category,
                field("EXIT", "进出关口|Customs gate", "office"),
                optional("ZONE", "自贸区主体|Free zone operator"),
            ],
            [procedure, permit],
        )
    if country == "HK":
        return row(
            country,
            "Hong Kong C&ED · Trade declaration",
            "商业登记或适用标识|Business registration or applicable ID",
            agency,
            [
                category,
                field("MOVE", "实际进出口日|Actual movement date", kind="date"),
                field("VEHICLE", "运输工具|Conveyance", kind="text"),
            ],
            [item("UNIT", "统计单位|Statistical unit", "history"), permit],
        )
    if country == "CH":
        return row(
            country,
            "BAZG / FOCBS · " + ("e-dec Import / Passar Import" if imp else "Passar Export"),
            "申报主体 UID 或适用标识|Trader UID or applicable ID",
            "代理识别|Representative ID",
            [
                category,
                field("BORDER", "边境机构|Border office", "office"),
                field("GDR", "货物申报参考|Goods declaration reference", "entry"),
                optional("TRANSPORT", "运输申报关联|Transport declaration link"),
            ],
            [item("STAT", "统计细分|Statistical key", "history", required="optional"), permit],
        )
    if country == "TW":
        return row(
            country,
            "關務署 · 貨物通關",
            "統一編號或適用識別|Trader ID",
            agency,
            [category, local, field("PORT", "進出港|Port")],
            [item("SPEC", "規格|Specification", kind="text", length=180), permit],
        )
    if country == "ID":
        return row(
            country,
            "Bea Cukai · " + ("PIB" if imp else "PEB"),
            "主体登记编号|Trader registration",
            agency,
            [category, local, field("GATE", "口岸|Port", "office")],
            [procedure, permit],
        )
    return {}
