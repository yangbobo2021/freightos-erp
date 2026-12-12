# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..boards.base import cell, group, label, note, option, route, suggestions, table
from ..boards.freight import ensure, lane
from ..tariff.parsing import FLOWS
from .common import ENTRIES
from .matching import prepare
from .models import Entry

REASONS = {
    "sku": "SKU",
    "lot": "批号|Lot",
    "price": "金额|Amount",
    "gross": "毛重|Gross",
    "packages": "件数|Packages",
    "words": "货描|Description",
    "manual": "未识别表格，使用未分配货项|No table detected. Unallocated cargo is listed",
    "classification": "请核对本地归类|Check local classification",
    "country": "原产地不一致|Origin differs",
    "hs": "编码不一致|Commodity code differs",
    "balance": "请核对合计金额|Check invoice balance",
    "columns": "列数不符|Unexpected number of columns",
    "total": "总额|Total",
    "reference": "发票号|Invoice reference",
    "currency": "币种|Currency",
    "issued": "开票日期|Issued",
    "net": "净重|Net",
    "unit_price": "单价|Unit price",
    "quantity": "数量|Quantity",
    "position": "序号|Position",
    "goods": "品名或 SKU 缺失|Name or SKU missing",
    "size": "行内容过长|Overlong line",
}


def clue(reason):
    if reason.startswith("conflict:"):
        topic = REASONS.get(reason.split(":")[-1], "栏目|Field").split("|")
        return label(["多个" + topic[0], "Conflicting " + topic[-1]], "warning")
    return label(REASONS.get(reason, reason))


def evidence(data):
    entries = data["entries"]

    def source(key):
        return entries.get(str(key)) or entries.get(key)

    details = []
    for i, m in enumerate(data["matches"], 1):
        item = source(m["cargo"])
        line = data["rows"][i - 1] if data["rows"] else {}
        skills = m["candidates"][0]["matched"] if m["candidates"] else []
        reasons = [REASONS[v].split("|") for v in skills]
        alternatives = [
            source(x["cargo"])["cargo"] for x in m["candidates"] if x["cargo"] != m["cargo"]
        ]
        details.append(
            [
                m["line"] or "",
                line.get("sku", ""),
                line.get("description", ""),
                " · ".join(
                    filter(
                        None, [item["cargo"]["sku"], item["cargo"]["lot"], item["cargo"]["goods"]]
                    )
                )
                if item
                else label("待认领|Unresolved", "warning"),
                label(["、".join(v[0] for v in reasons), ", ".join(v[-1] for v in reasons)]),
                item["code"] if item else "",
                line.get("price", ""),
                line.get("net", ""),
                ", ".join((x[1] + " · " + x[0]) for x in item["units"][:3]) if item else "",
                ", ".join(x["sku"] + " · " + (x["lot"] or x["goods"]) for x in alternatives),
            ]
        )
    sections = [
        table(
            "原件取值|Invoice fields",
            ["字段|Field", "取值|Value", "原文行|Source line"],
            [[clue(k), v, i] for k, results in data["found"].items() for v, i in results][:50],
        ),
        table(
            "发票逐行匹配|Proposed line matches",
            [
                "原文行|Line",
                "原件 SKU|Billed SKU",
                "品名|Text",
                "建议货项|Cargo",
                "相符项|Matches",
                "本地核定|Code",
                "行金额|Amount",
                "净重|Net",
                "历史单位|Unit history",
                "其他候选|Alternatives",
            ],
            details,
        ),
    ]
    if data["issues"]:
        sections.append(
            table(
                "待核对|Check",
                ["原文行|Line", "线索|Reason"],
                [[i or "—", clue(k)] for i, k in data["issues"]],
            )
        )
    return sections


def align(e, d):
    doc = d["document"]
    previous = d["replaced"] or e.invoices.filter(document=doc, void_reason="").first()
    data, values = prepare(e, doc, previous)
    count = sum(bool(m["cargo"]) for m in data["matches"]) if data["rows"] else 0
    total = len(data["rows"])
    return suggestions(
        "invoice",
        [
            option(
                doc.number + " · " + doc.filename,
                "使用原文、批次与货项余量核对。请补齐净重、单位和其他缺项。|Check source lines, lot and remaining cargo. Complete net mass, units and missing fields.",
                values,
                evidence(data),
                [f"对上 {count} / {total} 行", f"Matched {count} / {total} rows"],
            )
        ],
        "在本公司内核对发票、货项及同货主申报历史。|Align this invoice to cargo and reviewed entries from the same owner within this company.",
        [
            *(
                [
                    note(
                        [
                            f"将替换原发票 {previous.reference}，请核实调整依据。",
                            f"Replacing {previous.reference}. Explain the correction.",
                        ],
                        "warning",
                    )
                ]
                if previous
                else []
            ),
            note(
                "同一货项分多行时请核实各行件重和金额。建议不代表已完成申报。|Verify split allocations. Suggestions have no filing effect.",
                "warning",
            ),
        ],
    )


def plan(job):
    ensure(job.direction != "domestic", "请先核实进出口业务。")
    options = []
    for flow in ("import", "export") if job.direction == "import" else ("export", "import"):
        exp = flow == "export"
        country = (job.origin if exp else job.destination)[:2]
        party = job.shipper if exp else job.consignee
        previous = (
            Entry.objects.filter(
                workspace=job.workspace,
                shipment__customer=job.customer,
                shipment__mode=job.mode,
                shipment__origin=job.origin,
                shipment__destination=job.destination,
                party__iexact=party,
                flow=flow,
                jurisdiction=country,
                state__in=["approved", "accepted", "released"],
            )
            .exclude(shipment=job)
            .order_by("-updated_at", "-pk")
            .first()
        )
        values = dict(
            shipment=job.pk,
            flow=flow,
            jurisdiction=country,
            party=party,
            transport=job.hbl or (job.consol.mbl if job.consol_id else ""),
            applicable_on=str(timezone.localdate()),
        )
        if job.incoterm:
            values["incoterm"] = job.incoterm
        prev = ""
        if previous:
            prev = cell(previous.number, route(ENTRIES, previous.pk))
            values.update(
                {
                    k: getattr(previous, k)
                    for k in (
                        "office",
                        "declarant",
                        "declarant_id_code",
                        "party_id_code",
                        "representation",
                    )
                }
            )
        options.append(
            option(
                [f"{country} · {word}" for word in FLOWS[flow].split("|")],
                "来自本票及同货主、同方向和参与方的最近获批资料，请重核授权。|Based on this shipment and the latest approved same-party lane. Recheck mandate."
                if previous
                else "取自本票起讫地及收发货人，请补齐授权和当地资料。|From the shipment route and parties. Complete mandate and local information.",
                values,
                [
                    group(
                        "来源|Sources",
                        [
                            ("单票|Job", job.number),
                            ("路线|Route", lane(job)),
                            ("参与方|Party", party),
                            ("方式|Terms", job.incoterm),
                            ("参考申报|Prior entry", prev),
                        ],
                    )
                ],
            )
        )
    return suggestions(
        "new",
        options,
        "按本票路线区分出口与进口。|Prepare separate export and import cases for this route.",
    )
