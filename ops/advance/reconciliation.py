# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reconcile partner house lists. Never accept similarity scores as authority."""

import csv
import io
import re
import unicodedata
from collections import Counter
from decimal import Decimal
from hashlib import sha256

from rapidfuzz.fuzz import ratio, token_sort_ratio
from rest_framework.exceptions import ValidationError

from ..air.guards import canonical
from ..boards.base import label, option, suggestions, table
from ..boards.forms import area, choice, count, csvfile, lines, text
from ..boards.freight import amount_text, canonical_digest, ensure
from ..freight import verify_cargo
from ..localization import message as localized
from ..models import Stage

COLUMNS = "master,bill,reference,packages,gross,shipper,consignee"
LIMIT = 500
MISMATCH = {
    "master": "主单不符|Wrong master",
    "bill": "提运单不符|Bill mismatch",
    "duplicate": "重号|Duplicate",
    "reference": "参考号不符|Reference mismatch",
    "packages": "件数差异|Pieces",
    "gross": "重量差异|Gross mass",
    "shipper": "发货人差异|Shipper",
    "consignee": "收货人差异|Consignee",
    "missing": "未找到|Missing",
    "extra": "未匹配|Unmatched",
    "changed": "改配|Reassigned",
}
LIST = csvfile("partner", "对方分票核对表|Partner CSV", required=False, hint=COLUMNS)
CAVEAT = "按单号、参考号、收发货人和件重给出建议。分值用于排序，请逐行核实。|Ranked by bill, reference, parties and quantities. Review each row before saving."


def read(data):
    if not data:
        return []
    result = []
    try:
        reader = csv.reader(io.StringIO(data.lstrip("\ufeff"), newline=""), strict=True)
        ensure(next(reader, []) == COLUMNS.split(","), localized("核对表表头须为 {0}", COLUMNS))
        for row in reader:
            if not row:
                continue
            ensure(
                len(row) == 7
                and len(result) < LIMIT
                and all(len(v) <= 180 and "\x00" not in v for v in row),
                "每行须为 7 列，每列至多 180 字，最多 500 行。",
            )
            item = dict(zip(COLUMNS.split(","), map(str.strip, row), strict=True))
            ensure(
                item["master"]
                and item["bill"]
                and re.fullmatch(r"[0-9]{1,9}", item["packages"])
                and re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,3})?", item["gross"]),
                "请检查主分单、整数件数和公斤毛重。",
            )
            result.append(item)
    except csv.Error as exc:
        raise ValidationError("请检查 CSV 转义与换行。") from exc
    ensure(result, "清单没有分票。")
    return result


def normalize(v):
    return "".join(x for x in unicodedata.normalize("NFKC", v).casefold() if x.isalnum())


def bill(j, c):
    return c.mbl if j.direct else j.hbl


def jobs(c):
    entries = list(
        c.shipments.exclude(stage=Stage.CANCELLED)
        .prefetch_related("cargo_lines")
        .order_by("pk")[: LIMIT + 1]
    )
    ensure(c.mbl and 0 < len(entries) <= LIMIT, "请先核实主单号和 1 至 500 票在办业务。")
    if c.mode == "air":
        canonical(c.mbl)
    keys = set()
    for j in entries:
        key = normalize(bill(j, c))
        ensure(
            key and key not in keys and (not j.direct or len(entries) == 1),
            "分单缺漏或重号，直单只适用一票。",
        )
        keys.add(key)
        ensure(
            j.packages and j.weight and j.goods and j.shipper and j.consignee,
            "请补齐单票件重、品名和收发货人。",
        )
        verify_cargo(j)
    if c.mode == "air" and (file := c.airfiles.exclude(state="cancelled").first()):
        houses = {
            h.shipment_id: (normalize(h.label), h.pieces, h.weight) for h in file.houses.all()
        }
        ensure(
            houses == {j.pk: (normalize(bill(j, c)), j.packages, j.weight) for j in entries}
            and file.pieces == sum(j.packages for j in entries)
            and file.weight == sum(j.weight for j in entries),
            "航空档案与分票件重不符。",
        )
    return entries


def source(j, c):
    return dict(
        master=c.mbl,
        bill=bill(j, c),
        reference=j.reference or j.number,
        packages=str(j.packages),
        gross=amount_text(j.weight),
        shipper=j.shipper,
        consignee=j.consignee,
    )


def features(x):
    return {k: normalize(x[k]) for k in ("bill", "shipper", "consignee", "reference", "master")} | {
        "packages": int(x["packages"]),
        "gross": Decimal(x["gross"]),
    }


def similarity(a, b):
    exact = a["bill"] == b["bill"]
    ref = a["reference"] and a["reference"] == b["reference"]
    score = (54 if exact else 0.23 * ratio(a["bill"], b["bill"])) + (16 if ref else 0)
    score += sum(8 for k in ("packages", "gross") if a[k] == b[k])
    score += sum(0.07 * token_sort_ratio(a[k], b[k]) for k in ("shipper", "consignee"))
    return round(score, 1), bool(exact), bool(ref)


def reconcile(entries, c, raw):
    records = read(raw)
    partners = [features(x) for x in records]
    actual = [source(x, c) for x in entries]
    local = [features(x) for x in actual]
    candidates = []
    for i, a in enumerate(local):
        for n, b in enumerate(partners, 1):
            rank, exact, ref = similarity(a, b)
            if exact or ref or rank >= 40:
                candidates.append((exact, ref, rank, -i, -n))
    allocated = {}
    assigned = set()
    for _, _, rank, i, n in sorted(candidates, reverse=True):
        if -i not in allocated and -n not in assigned:
            allocated[-i] = (-n, rank)
            assigned.add(-n)
    duplicates = Counter(x["bill"] for x in partners)
    rows = []
    for i, j in enumerate(entries):
        n, score = allocated.get(i, (0, 0))
        flags = []
        if n:
            item = partners[n - 1]
            if duplicates[item["bill"]] > 1:
                flags.append("duplicate")
            flags += [
                k for k, v in local[i].items() if v != item[k] and (k != "reference" or item[k])
            ]
        elif raw:
            flags.append("missing")
        rows.append(dict(shipment=j.pk, expected=actual[i], row=n, rank=score, flags=flags))
    unused = sorted(set(range(1, len(records) + 1)) - assigned)
    return dict(
        rows=rows,
        source=records,
        unmatched=unused,
        sha256=sha256(raw.encode()).hexdigest() if raw else "",
    )


def explain(v):
    if not v["rows"]:
        return None
    rows = []
    for item in v["rows"]:
        n = item["row"]
        p = v["source"][n - 1] if n else {}

        def info(x):
            if not x:
                return ""
            return " · ".join(
                [
                    x["bill"],
                    x["reference"],
                    x["packages"] + " / " + x["gross"] + " kg",
                    x["shipper"],
                    x["consignee"],
                ]
            )

        codes = item["flags"]
        if "selected" in item and item["selected"] != n:
            codes = [*codes, "changed"]
        flags = (
            label(
                tuple(" / ".join(MISMATCH[k].split("|")[i] for k in codes) for i in [0, 1]), "held"
            )
            if codes
            else ""
        )
        rows.append(
            [
                info(item["expected"]),
                n or "",
                info(p),
                item["rank"] if n else "",
                item.get("selected", n) or "",
                flags,
            ]
        )
    for n in v["unmatched"]:
        rows.append(["", n, info(v["source"][n - 1]), "", "", label(MISMATCH["extra"], "held")])
    return table(
        "分票核对|House reconciliation",
        [
            "单票资料|Expected",
            "建议行|Source row",
            "对方资料|Partner",
            "匹配分|Score",
            "采用行|Selected",
            "检查|Review",
        ],
        rows,
    )


def match(r, raw):
    entries = jobs(r.consol)
    result = reconcile(entries, r.consol, raw)
    existing = {h.shipment_id: h for h in r.houses.all()}
    values = []
    for j, row in zip(entries, result["rows"], strict=True):
        old = existing.get(j.pk)
        separate = old and not j.direct and r.policy.reporting != "combined"
        values.append(
            dict(
                shipment=str(j.pk),
                row=row["row"],
                reference=old.reference if old else bill(j, r.consol),
                filer=old.filer if separate else r.filer,
                identifier=old.identifier if separate else r.identifier,
                **{
                    k: getattr(old, k, "")
                    for k in ("link_key", "shipper_address", "consignee_address", "party")
                },
            )
        )
    notes = (
        "核对外部分票表|Reconcile partner rows"
        if raw
        else "按本公司运单准备|Build from current bills"
    )
    return suggestions(
        "details",
        [
            option(
                notes,
                CAVEAT,
                dict(rows=values, partner=raw or "", basis=canonical_digest(result)),
                [explain(result)],
            )
        ],
        CAVEAT,
    )


def fields(r):
    entries = jobs(r.consol)
    options = {str(j.pk): [j.number + " · " + bill(j, r.consol)] * 2 for j in entries}
    return [
        csvfile("partner", "核对表|Source list", required=False, readonly=True),
        text("basis", "核对依据|Basis", 64, False, readonly=True),
        lines(
            "rows",
            "分票报送责任|House responsibilities",
            [
                choice("shipment", "单票|Shipment", options),
                count(
                    "row",
                    "采用行（0 表示未匹配）|Selected row (0 if none)",
                    lo=0,
                    hi=LIMIT,
                    default=0,
                ),
                text("reference", "本票报送参考号|Filing reference", 100),
                text("filer", "申报人|Filer", 160),
                text("identifier", "申报人标识|Filer ID", 80),
                text(
                    "link_key",
                    "关联申报索引|Link key",
                    120,
                    not entries[0].direct and r.policy.reporting != "combined",
                ),
                text(
                    "shipper_address", "发货人地址|Shipper address", 280, r.policy.require_address
                ),
                text(
                    "consignee_address",
                    "收货人地址|Consignee address",
                    280,
                    r.policy.require_address,
                ),
                text("party", "通知方或补充方|Notify or supplementary party", 160, False),
            ],
            hi=LIMIT,
        ),
        area("correction", "差异或更改的核实依据|Reconciliation evidence", 300),
    ]


def save(board, r, d):
    from ..access import Conflict, revise
    from .models import ReportHouse

    entries = jobs(r.consol)
    result = reconcile(entries, r.consol, d["partner"])
    if d["basis"] and canonical_digest(result) != d["basis"]:
        raise Conflict("核对基础已发生变化，请重新匹配。")
    rows = {int(x["shipment"]): x for x in d["rows"]}
    ensure(
        len(rows) == len(d["rows"]) and set(rows) == {j.pk for j in entries},
        "请完整覆盖每票且不得重复。",
    )
    ensure(len({x["reference"].casefold() for x in rows.values()}) == len(rows), "报送参考号重复。")
    chosen = set()
    issue = bool(result["unmatched"])
    for item in result["rows"]:
        row = rows[item["shipment"]]
        if r.policy.reporting == "combined" or entries[0].direct:
            ensure(
                (row["identifier"], row["filer"]) == (r.identifier, r.filer),
                "整份报送须由同一方负责。",
            )
        n = row["row"]
        ensure(n <= len(result["source"]) and n not in chosen, "清单中不存在该行或该行已占用。")
        if n:
            chosen.add(n)
        issue = issue or bool(item["flags"]) or item["row"] != n
        item["selected"] = n
    ensure(not issue or d["correction"], "请核对所有差异、遗漏与改配，补入核实依据。")
    r.houses.all().delete()
    ReportHouse.objects.bulk_create(
        [
            ReportHouse(
                workspace=board.ws,
                report=r,
                shipment_id=pk,
                **{k: v for k, v in x.items() if k not in ("shipment", "row")},
            )
            for pk, x in rows.items()
        ]
    )
    revise(r, editor=board.req.member, proposal=result, correction=d["correction"])
