# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Invoice observations. Empty fields are business findings, not form failures."""

from dataclasses import replace

from ..boards.forms import area, code, count, day, lines, number, proof, text

FMC_FIELDS = {
    "received": "原票收件日|Invoice received",
    "party": "原票往来单位|Party on invoice",
    "unit": "票载箱号|Container",
    "bills": "票载提单号|Bills of lading",
    "port": "进口卸港代码|Discharge port",
    "liability": "被计费人责任依据|Basis of liability",
    "net": "本项票面金额|Invoice amount for this charge",
    "currency": "票载币种|Invoice currency",
    "rule": "费率条款号|Rate rule",
    "agreement": "合同或费率本|Agreement or tariff",
    "free": "允许免费天数|Free days allowed",
    "free_start": "免费起日|Free from",
    "free_end": "免费止日|Free through",
    "no_free": "零免期的书面说明|Zero free time evidence",
    "relief": "已减免金额|Relief",
    "earliest": "进口可提日或出口最早还重日|Availability or earliest return",
    "date_source": "上述日期凭证|Date evidence",
    "contact": "减免、退款或异议联系人与联系方式|Dispute contact",
    "procedure": "公开异议申请说明网址|Public dispute procedure URL",
    "window": "可申请天数|Days allowed to file",
    "reply": "答复期限说明|Resolution timeframe",
    "conformity": "开票方关于适用规则的声明凭据|Issuer's compliance certification",
    "contribution": "开票方关于未造成或促成费用的声明凭据|Non-contribution certification",
    "original": "收到的原始账单签发日|Original invoice issue date",
    "upstream": "原始账单参考号|Original invoice reference",
    "party_correction": "更正被计费方的原票及更正依据|Evidence of billed party correction",
}
TITLES = {
    **FMC_FIELDS,
    "invoice": "实际账单号|Invoice number",
    "issued": "实际出账日|Issue date",
    "due": "到期日|Due date",
    "periods": "每日收费区间与天数|Charge intervals and days",
    "missing": "漏列日期|Missing dates",
    "outside": "多列日期|Unexpected dates",
    "rates": "逐日费率|Daily rates",
    "bands": "收费区间|Charge period",
    "gross": "减免前合计|Gross charges",
    "issue_by": "最迟开票日|Issue by",
    "receipt": "原件核对|Original evidence",
    "changed": "更正识别结果的依据|Correction evidence",
}


def inputs(a):
    fields = [
        day("received", TITLES["received"]),
        text("invoice", TITLES["invoice"], 100),
        day("issued", TITLES["issued"]),
        day("due", TITLES["due"]),
        text("party", TITLES["party"], 160),
        code("unit", TITLES["unit"], 26),
        area(
            "bills",
            TITLES["bills"],
            5000,
            hint="填写本箱涉及的主单或全部相关分单，用逗号分隔。|Master or all related house numbers, separated by commas.",
        ),
    ]
    if a.tariff.flow == "import":
        fields.append(code("port", TITLES["port"], 8))
    fields += [
        text("liability", TITLES["liability"], 300),
        code("currency", TITLES["currency"], 8),
        number("net", TITLES["net"], 0, "99999999999999.999"),
        text("agreement", TITLES["agreement"]),
        text("rule", TITLES["rule"], 160),
        count("free", TITLES["free"], 0, 36500),
        day("free_start", TITLES["free_start"]),
        day("free_end", TITLES["free_end"]),
    ]
    if a.tariff.free == 0:
        fields.append(text("no_free", TITLES["no_free"], 300))
    fields += [
        lines(
            "bands",
            "票载收费区间及单日费率，含首尾日|Billed intervals and daily rates, inclusive",
            [
                day("first", "从|From", False),
                day("last", "至，单日可空|Through, omit for one day", False),
                number("rate", "每日费率|Rate per day", 0, required=False),
            ],
            0,
            250,
            hint="跳过未计费日期，每档连续区间一行。|One row per uninterrupted rate period. Skip uncharged days.",
        ),
        number("relief", TITLES["relief"], 0, "99999999999999.999"),
        day("earliest", TITLES["earliest"]),
        text("date_source", TITLES["date_source"], 300),
    ]
    if a.regime == "nvocc":
        fields += [day("original", TITLES["original"]), text("upstream", TITLES["upstream"])]
    fields += [
        text("party_correction", TITLES["party_correction"], 300),
        text("contact", TITLES["contact"], 240),
        text("procedure", TITLES["procedure"], 800),
        count("window", TITLES["window"], 0, 3650),
        text("reply", TITLES["reply"], 300),
        area("conformity", TITLES["conformity"], 300),
        area("contribution", TITLES["contribution"], 300),
        proof("原件及逐项核对凭据|Invoice and item verification evidence"),
    ]
    return [replace(f, required=f.key in ("evidence", "received")) for f in fields]
