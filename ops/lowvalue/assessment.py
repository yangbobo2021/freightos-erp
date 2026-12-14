# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate each physical parcel, aggregate values and propose a treatment."""

import csv
import io
import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from itertools import batched

from rest_framework.exceptions import ValidationError

from ..boards.freight import amount_text, canonical_digest, ensure
from ..dossiers.common import shipment_facts
from ..entries.validation import attrs
from ..exchange import service as fx
from ..freight import verify_cargo
from ..models import Stage
from ..money import formatted, require_amount
from ..movement import REVIEWED
from ..regions import COUNTRY_CODES
from .models import ParcelItem
from .signals import analyze

COLUMNS = "tracking,order,seller,buyer,recipient,address,tax_ref,item,description,origin,hs,units,gross,value,currency,control"
REPLIES = "tracking,action,reference,at,note"
MAX_ROWS = 5000
SIZE = 4_500_000
FLAGS = {
    "ordinary": "全常规方案|Full-entry plan",
    "control": "专项或待核实|Special handling or uncertain",
    "code": "归类缺失或不适用|Code missing or excluded",
    "tax": "税务凭据缺失|Tax reference missing",
    "value": "合并金额超限|Over group limit",
    "related": "同组另有批次|Related batch",
    "group": "同组货件有例外|Related exception",
    "operator": "人工转常规|Manual diversion",
    "zero": "零值或折算不足|Nil or rounded down",
}
TREATMENT = {"bulk": "批量办理|Bulk", "full": "转常规|Full entry"}
CONSIGNMENT = "tracking order seller buyer recipient address tax_ref".split()


def checksum(raw):
    return sha256(raw.encode()).hexdigest()


def identity(raw):
    key = unicodedata.normalize("NFKC", raw).upper().strip()
    ensure(
        re.fullmatch(r"[A-Z0-9][A-Z0-9._/-]{0,79}", key),
        "追踪号仅限 1 至 80 位字母、数字、点、斜线、下划线或短横线。",
    )
    return key


def records(raw, columns):
    try:
        f = csv.reader(io.StringIO(raw.lstrip("\ufeff"), newline=""), strict=True)
        keys = columns.split(",")
        ensure(next(f, []) == keys, "表头应为 " + columns)
        for seq, row in enumerate(f, 1):
            ensure(
                seq <= MAX_ROWS
                and len(row) == len(keys)
                and all(len(x) <= 300 and "\x00" not in x for x in row),
                f"请检查第 {seq} 行列数、字符和 5000 行上限。",
            )
            yield seq, dict(zip(keys, [x.strip() for x in row], strict=True))
    except csv.Error as exc:
        raise ValidationError("请核对 CSV 字段及引号。") from exc


def validate_line(x, n):
    required = set(COLUMNS.split(",")) - {"hs", "tax_ref"}
    ensure(all(x[k] for k in required), f"第 {n} 行缺少必填资料。")
    ensure(
        len(x["order"]) <= 80
        and len(x["recipient"]) <= 180
        and max(len(x[k]) for k in ("seller", "buyer", "item", "tax_ref")) <= 120,
        f"第 {n} 行订单、收件人或参考号过长。",
    )
    x["currency"] = x["currency"].upper()
    x["origin"] = x["origin"].upper()
    ensure(
        x["origin"] in COUNTRY_CODES and re.fullmatch("[A-Z]{3}", x["currency"]),
        f"第 {n} 行请核对原产地和币种。",
    )
    ensure(
        re.fullmatch("[0-9]{0,16}", x["hs"])
        and re.fullmatch("[0-9]{1,9}", x["units"])
        and int(x["units"]) > 0,
        f"第 {n} 行请核对代码和件数。",
    )
    ensure(
        all(re.fullmatch(r"[0-9]{1,14}(\.[0-9]{1,3})?", x[k]) for k in ("gross", "value"))
        and 0 < Decimal(x["gross"]) < 10**10,
        f"第 {n} 行请核实公斤毛重与金额。",
    )
    ensure(
        x["control"] in ("standard", "excise", "restricted", "other", "unknown"),
        f"第 {n} 行监管标识无效。",
    )
    return require_amount(x["value"], x["currency"], positive=False)


def business(j, p, rates, on, *, historical=False):
    ensure(
        j.stage != Stage.CANCELLED
        and (historical or j.stage not in (Stage.RELEASED, Stage.DELIVERED, *Stage.concluded())),
        "请核实单票交付状态。",
    )
    ensure(
        j.mode == p.mode and j.destination[:2] == p.jurisdiction and j.direction != "domestic",
        "请核对申报地区、方式和单票方向。",
    )
    ensure(
        p.valid_from <= on <= p.valid_until
        and (p.state == "active" or (historical and p.state == "superseded")),
        "方案不在核定适用期。",
    )
    if rates:
        fx.verify(rates, on, "customs", p.jurisdiction)
    verify_cargo(j)
    return dict(
        shipment={
            **shipment_facts(j),
            "hbl": j.hbl,
            "direct": j.direct,
            "master": attrs(j.consol, "number mbl carrier voyage etd eta".split())
            if j.consol_id
            else None,
        },
        program=attrs(
            p,
            "code edition scheme jurisdiction mode channel authorization currency limit inclusive aggregate hs_digits excluded tax_proof".split(),
        ),
        applicable_on=on.isoformat(),
        fx=fx.source(rates),
    )


def group(p, line):
    if p.aggregate == "order":
        return canonical_digest("order", line["seller"].casefold(), line["order"].casefold())
    if p.aggregate == "buyer":
        return canonical_digest("buyer", line["buyer"].casefold())
    return canonical_digest("parcel", identity(line["tracking"]))


def existing(ws, p, on, ids, keys):
    current = ParcelItem.objects.filter(workspace=ws, jurisdiction=p.jurisdiction, entered=True)
    for group_ids in batched(ids, 450):
        duplicate = (
            current.filter(identity__in=group_ids).values_list("tracking", flat=True).first()
        )
        ensure(not duplicate, "包裹已在其他活动批次。" + str(duplicate or ""))
    if p.aggregate not in ("order", "buyer"):
        return set()
    result = set()
    for group_ids in batched(keys, 450):
        result.update(
            current.filter(applicable_on=on, group_key__in=group_ids).values_list(
                "group_key", flat=True
            )
        )
    return result


def assess(board, d):
    p = d["program"]
    j = d["shipment"]
    rates = d["rates"]
    on = d["applicable_on"]
    ensure(
        not j.parcel_batches.exclude(state__in=["void", "rejected"]).exists(),
        "单票已有在办低值批次。",
    )
    snapshot = business(j, p, rates, on)
    info = {}
    items = set()
    groups = defaultdict(Decimal)
    flagged = set()
    for n, x in records(d["original"], COLUMNS):
        amount = validate_line(x, n)
        ident = identity(x["tracking"])
        ensure((ident, x["item"].casefold()) not in items, f"第 {n} 行同包裹项号重复。")
        items.add((ident, x["item"].casefold()))
        if ident not in info:
            info[ident] = dict(
                identity=ident,
                tracking=x["tracking"],
                order=x["order"],
                group_key=group(p, x),
                details={k: x[k] for k in CONSIGNMENT} | {"items": []},
                gross=Decimal(0),
                value=Decimal(0),
                flags=set(),
            )
        parcel = info[ident]
        ensure(
            all(parcel["details"][k] == x[k] for k in CONSIGNMENT),
            f"第 {n} 行同包裹的当事方、追踪号、税务或订单不一致。",
        )
        value = fx.convert(
            rates if x["currency"] != p.currency else None,
            amount,
            x["currency"],
            p.currency,
            on,
            "customs",
            p.jurisdiction,
        )
        parcel["details"]["items"].append(
            {k: v for k, v in x.items() if k not in CONSIGNMENT}
            | {"converted": formatted(value, p.currency)}
        )
        parcel["gross"] += Decimal(x["gross"])
        parcel["value"] += value
        groups[parcel["group_key"]] += value
        flags = parcel["flags"]
        if p.aggregate == "full":
            flags.add("ordinary")
        if not value:
            flags.add("zero")
        if x["control"] != "standard" or j.category in REVIEWED:
            flags.add("control")
        if p.tax_proof and not x["tax_ref"]:
            flags.add("tax")
        if len(x["hs"]) < p.hs_digits or (
            p.excluded and (not x["hs"] or x["hs"].startswith(tuple(p.excluded)))
        ):
            flags.add("code")
        if flags:
            flagged.add(parcel["group_key"])
    ensure(info, "请提供包裹货项。")
    gross = sum(x["gross"] for x in info.values())
    ensure(
        j.packages == len(info) and j.weight == gross,
        f"清单共有 {len(info)} 包、{amount_text(gross)} kg，与单票总件重不符。",
    )
    total = require_amount(sum(groups.values()), p.currency, positive=False)
    seen = existing(board.ws, p, on, info, groups)
    counts = Counter()
    for row in info.values():
        key = row["group_key"]
        flags = row["flags"]
        value = groups[key]
        if p.aggregate != "full" and (value > p.limit or (not p.inclusive and value == p.limit)):
            flags.add("value")
        if key in seen:
            flags.add("related")
        if key in flagged and not flags:
            flags.add("group")
        row["details"]["group_value"] = formatted(value, p.currency)
        row["flags"] = sorted(flags)
        row["treatment"] = "full" if flags else "bulk"
        counts[row["treatment"]] += 1
    core = dict(
        snapshot=snapshot,
        sha256=checksum(d["original"]),
        gross=gross,
        amount=total,
        record_count=len(items),
        parcel_count=len(info),
    )
    analyze(board.ws, p, on, info)
    basis = canonical_digest(
        core, [(k, row["flags"], row["details"].get("review")) for k, row in info.items()]
    )
    return core, info, counts, basis
