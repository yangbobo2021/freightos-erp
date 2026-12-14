# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Recommend a pack from the instruction, type of goods, movement and reviewed originals."""

from collections import defaultdict

from ..access import Conflict, revise
from ..boards.base import label, option, suggestions, table
from ..boards.forms import choice, count, lines, proof, ref, text
from ..boards.freight import digest, ensure
from ..models import Stage
from ..movement import REVIEWED, Category, Direction, Mode
from .common import CERTIFICATES, ISSUED, PROOFS, PURPOSES, shipment_facts
from .models import Deliverable
from .service import check_attachment, items, update

SCENARIOS = {
    "trade": "贸易交单|Trade documents",
    "credit": "信用证交单|Letter of credit",
    "customs": "报关资料|Customs",
    "carrier": "承运交接|Carrier",
    "delivery": "提货与交付|Delivery",
    "custom": "指定清单|Custom list",
}
MEDIUM = {
    "electronic": "电子交单|Electronic",
    "courier": "快递寄单|Courier",
    "hand": "当面交接|In person",
    "portal": "合作方平台|Partner platform",
}
FLOW = {"out": "交出|Outbound", "in": "接收|Inbound"}
PREFER = {
    "none": "按委托核对|Check instructions",
    "origin": "非优惠|Non-preferential",
    "preference": "优惠|Preferential",
}


def default_kinds(r, origin):
    j = r.shipment
    transport = "mbl" if j.direct else "hbl"
    if r.purpose == "delivery":
        kinds = (
            [transport, "pod"]
            if r.gate in (Stage.DELIVERED, Stage.CLOSED)
            else [transport, "packing"]
        )
    elif r.purpose == "carrier":
        kinds = (
            ["booking", "si", "packing"]
            if j.direction != Direction.IMPORT
            else [transport, "packing"]
        )
    elif j.direction == Direction.DOMESTIC:
        kinds = ["packing", "invoice"]
    else:
        kinds = ["invoice", "packing", transport]
        if j.mode == Mode.PARCEL and r.purpose == "trade":
            kinds = ["invoice", "packing"]
        if r.purpose == "credit":
            kinds.append("insurance")
    if origin in ("preference", "origin"):
        kinds.append(origin)
    if (
        j.category == Category.HAZARDOUS
        or j.cargo_lines.filter(void_reason="", category=Category.HAZARDOUS).exists()
    ):
        kinds.append("declaration")
    if j.category in REVIEWED and j.category != Category.HAZARDOUS:
        kinds.append(
            "condition" if j.category in (Category.COLD, Category.MEDICAL) else "regulated"
        )
    if j.category in (Category.FRESH, Category.FOOD, Category.LIVE):
        kinds.append("inspection")
    return list(dict.fromkeys(kinds))


def pool(r):
    documents = list(
        r.shipment.documents.filter(archived_reason="", reviewed_by__isnull=False)
        .defer("text", "data")
        .order_by("pk")
    )
    certs = list(
        r.shipment.trade_certificates.filter(state="verified")
        .select_related("document", "shipment")
        .defer("document__text", "document__data")
        .order_by("pk")
    )
    checksum = digest(
        shipment_facts(r.shipment),
        [(d.pk, d.version, d.checksum) for d in documents],
        [(c.pk, c.version) for c in certs],
        list(r.shipment.cargo_lines.values_list("pk", "version").order_by("pk")),
    )
    by_kind = defaultdict(list)
    for d in documents:
        by_kind[d.kind].append(d)
    for c in certs:
        if (
            c.effective <= r.due
            and (not c.expires or c.expires >= r.due)
            and c.document.version == c.file_version
            and not c.document.archived_reason
        ):
            from .common import fresh

            if fresh(c):
                by_kind[c.kind].append(c)
    return by_kind, checksum


def recommend(r, d):
    by_kind, signature = pool(r)
    result, explanations = [], []
    for kind in default_kinds(r, d["origin"]):
        matches = by_kind[kind]
        chosen = matches[0] if len(matches) == 1 else None
        certified = kind in CERTIFICATES
        line = dict(kind=kind, name=PURPOSES[kind].split("|")[0], copies=1, originals=0)
        if chosen:
            line["certificate" if certified else "document"] = chosen.pk
        explanations.append(
            [
                label(PURPOSES[kind]),
                len(matches),
                chosen.number if chosen else "",
                label(
                    "唯一匹配|Single match"
                    if chosen
                    else "请选择|Choose"
                    if matches
                    else "待收集|Missing"
                ),
            ]
        )
        result.append(line)
    n = sum("certificate" in i or "document" in i for i in result)
    return suggestions(
        "list",
        [
            option(
                "交单建议|Suggested checklist",
                [f"{n} / {len(result)} 项已有唯一依据", f"{n} / {len(result)} with one match"],
                {"items": result, "snapshot": signature},
                [
                    table(
                        "可用凭据|Available evidence",
                        ["类别|Kind", "匹配数|Matches", "选中|Selected", "处理|Action"],
                        explanations,
                    )
                ],
            )
        ],
        "依据委托场景、方向和货物类别起草。按适用合同、信用证、监管和收件方要求增减；仅自动选择已复核且唯一的同类资料。|Draft by purpose, direction and cargo. Confirm the contract, credit terms, regulatory and recipient requirements. Only unique reviewed matches are suggested.",
    )


def list_fields(r):
    return [
        lines(
            "items",
            "交单要求|Required items",
            [
                text("name", "文件名称或用途|Name or purpose", 160),
                choice("kind", "类型|Kind", PURPOSES),
                count("originals", "正本|Originals", 0, 999, default=0),
                count("copies", "副本|Copies", 0, 999, default=1),
                ref("document", "普通文件，已复核|Reviewed document", PROOFS, False),
                ref("certificate", "申请类证明|Certificate record", ISSUED, False),
            ],
        ),
        text("snapshot", "建议版本|Suggested version", 64, False, readonly=True),
        proof("清单及份数确认依据|Checklist and count authority"),
    ]


def bind(r, item, x):
    certificate = x["certificate"]
    document = x["document"]
    ensure(not (certificate and document), "每项仅关联普通文件或证明档案中的一种。")
    if certificate:
        document = certificate.document
    if document:
        item.document = document
        item.certificate = certificate
        check_attachment(item, r.due)
        item.state = "ready"


def add_requirements(board, r, d):
    if d["snapshot"] and d["snapshot"] != pool(r)[1]:
        raise Conflict("原件或货项已有变化，请重新比对。")
    ensure(
        r.items.exclude(state="void").count() + len(d["items"]) <= 100,
        "请将超出一批上限的文件单独交接。",
    )
    labels = {x.casefold() for x in r.items.values_list("name", flat=True)}
    for item in d["items"]:
        key = item["name"].casefold()
        ensure(key not in labels, "请使用不同的项目名称。")
        labels.add(key)
        ensure(item["originals"] + item["copies"] > 0, "请指定正本或副本份数。")
        row = Deliverable(
            workspace=board.ws,
            dossier=r,
            **{k: item[k] for k in ("kind", "name", "originals", "copies")},
        )
        bind(r, row, item)
        row.save()
    update(board.req, r, "collect", d["evidence"])


def supply_fields(p):
    candidates = [i for i in items(p) if i.state != "accepted"]
    return [
        lines(
            "items",
            "补齐或替换|Supply or replace",
            [
                choice("item", "交单项目|Required item", {x.id: x.name for x in candidates}),
                ref("document", "普通文件，已复核|Reviewed document", PROOFS, False),
                ref("certificate", "申请类证明|Verified certificate", ISSUED, False),
            ],
            hi=max(len(candidates), 1),
        ),
        proof("补正依据|Correction evidence"),
    ]


def supply(board, p, d):
    editable = {str(i.id): i for i in items(p) if i.state != "accepted"}
    for x in d["items"]:
        row = editable.pop(x["item"], None)
        ensure(row, "同一项不能重复。")
        ensure(x["document"] or x["certificate"], "请选择已复核单证或证明。")
        bind(p, row, x)
        revise(row, receipt="", received_at=None)
    update(board.req, p, "collect", d["evidence"])
