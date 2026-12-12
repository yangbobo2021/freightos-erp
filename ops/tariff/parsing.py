# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Licensed CSV, a USITC JSON edition or a single public UK tariff resource."""

import csv
import gzip
import hashlib
import html
import io
import json
import re
from datetime import date

from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from .models import TariffBook, TariffFile, TariffItem

LIMIT = 64 * 1024 * 1024
COLUMNS = ("code", "description", "hierarchy", "unit", "usable", "note")
FLOWS = {"import": "进口|Import", "export": "出口|Export"}
KINDS = {
    "csv": "授权资料|Licensed CSV",
    "hts": "美国 HTS 归档|USITC archive",
    "uk": "英国税则查询|UK Online Tariff",
}
BRITISH = "https://www.trade-tariff.service.gov.uk/uk/api/v2/commodities/"


def clean(raw):
    return " ".join(html.unescape(re.sub(r"</?\w+[^>]*>", " ", str(raw or ""))).split())


def digits(v):
    return re.sub(r"[. -]", "", str(v))


def licensed(raw):
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    ensure(sorted(rows.fieldnames or []) == sorted(COLUMNS), "请核对税则表头。")
    for n, x in enumerate(rows, 2):
        ensure(
            None not in x and all(value is not None for value in x.values()),
            f"第 {n} 条列数不完整。",
        )
        ensure(x["usable"].strip() in ("0", "1"), "可选标记须为 1 或 0。")
        yield {
            **{k: v.strip() for k, v in x.items()},
            "code": digits(x["code"]),
            "usable": x["usable"].strip() == "1",
        }


def hts(raw):
    data = json.loads(raw)
    ensure(isinstance(data, list), "请使用 USITC 归档中的 JSON 文件。")
    path = {}
    for n, x in enumerate(data, 1):
        level = int(x["indent"])
        ensure(0 <= level <= 40, "归档层级异常。")
        path = {i: v for i, v in path.items() if i < level}
        description = clean(x["description"])
        code = digits(x["htsno"] or "")
        hierarchy = " / ".join(path.values())
        path[level] = description
        if not code:
            continue
        ensure(len(code) in (4, 6, 8, 10), f"第 {n} 条税则号长度无效。")
        yield dict(
            code=code,
            description=description,
            hierarchy=hierarchy,
            unit=", ".join(x["units"] or []),
            usable=len(code) == 10,
            note="",
            detail={"row": n, "notes": len(x.get("footnotes") or []), "indent": level},
        )


def british(raw, expected, flow, start, end):
    root = json.loads(raw)
    data = root["data"]
    attrs = data["attributes"]
    links = data["relationships"]
    ensure(
        attrs["goods_nomenclature_item_id"] == expected and attrs["declarable"] is True,
        "返回税号不符或不适用于申报。",
    )
    for k, limit in (("validity_start_date", start), ("validity_end_date", end)):
        if attrs.get(k):
            val = date.fromisoformat(attrs[k][:10])
            ensure(
                val <= limit if k == "validity_start_date" else val >= limit,
                "选定资料日期超出返回的有效范围。",
            )
    included = {(r["type"], r["id"]): r for r in root["included"]}

    def get(item):
        return included[item["type"], item["id"]]

    def name(x):
        return clean(x.get("description_plain") or x["description"])

    parents = []
    for key in ("chapter", "heading", "ancestors"):
        v = links[key]["data"]
        if v:
            for record in v if isinstance(v, list) else [v]:
                parents.append(name(get(record)["attributes"]))
    metadata = {}
    for item in links[flow + "_measures"]["data"]:
        measure = get(item)
        target = measure["relationships"]["measure_type"]["data"]
        metadata[target["id"]] = name(get(target)["attributes"])
    yield dict(
        code=expected,
        description=name(attrs),
        hierarchy=" / ".join(parents),
        unit="",
        usable=True,
        note="",
        detail={
            "measures": metadata,
            "source_id": str(data["id"]),
            "valid_from": attrs.get("validity_start_date"),
            "valid_until": attrs.get("validity_end_date"),
        },
    )


def records(raw, d):
    ensure(0 < len(raw) <= LIMIT and b"\x00" not in raw, "文件为空、格式错误或超过 64 MiB。")
    try:
        fmt = d["format"]
        rows = (
            hts(raw)
            if fmt == "hts"
            else british(raw, d["code"][-10:], d["flow"], d["valid_from"], d["valid_until"])
            if fmt == "uk"
            else licensed(raw)
        )
        seen = set()
        any_items = False
        for n, x in enumerate(rows, 1):
            ensure(n <= 100000, "同一资料版本最多支持十万个税号。")
            code = x["code"]
            ensure(
                re.fullmatch(r"[0-9]{2,14}", code) and (not x["usable"] or len(code) >= 6),
                f"第 {n} 个税号格式不符。",
            )
            ensure(code not in seen, "同版出现重复税号。")
            ensure(
                x["description"]
                and len(x["unit"]) <= 120
                and sum(len(x[k]) for k in ("description", "hierarchy", "note")) <= 20000,
                "品目说明缺失或内容过长。",
            )
            ensure(
                not any("\x00" in v for v in x.values() if isinstance(v, str)), "税则含有异常字符。"
            )
            seen.add(code)
            any_items = any_items or x["usable"]
            yield x
        ensure(any_items, "税则缺少可供核对的具体品目。")
    except (
        KeyError,
        AttributeError,
        TypeError,
        UnicodeError,
        ValueError,
        csv.Error,
        RecursionError,
    ) as e:
        raise ValidationError("无法完整解析税则，检查原件类型、字段及层级。") from e


def stage(board, d, raw):
    ensure(d["valid_until"] >= d["valid_from"], "税则有效期顺序有误。")
    code = d["code"]
    ensure(re.fullmatch("[A-Z0-9_.-]+", code), "请使用字母、数字和 . _ - 组成资料代码。")
    if d["format"] == "csv":
        ensure(not code.startswith(("UK-API-", "US-HTS")), "请使用独立的授权资料代码。")
    prior = TariffBook.objects.filter(workspace=board.ws, code=code)
    ensure(
        not prior.exclude(jurisdiction=d["jurisdiction"], flow=d["flow"]).exists(),
        "该目录代码对应其他国家或流向。",
    )
    ensure(not prior.filter(edition=d["edition"]).exists(), "资料版本号重复。")
    b = board.add(
        TariffBook,
        "TB",
        author=board.req.member,
        checksum=hashlib.sha256(raw).hexdigest(),
        rows=0,
        usable=0,
        **d,
    )
    pending = []
    for row in records(raw, d):
        pending.append(TariffItem(workspace=board.ws, book=b, **row))
        b.rows += 1
        b.usable += int(row["usable"])
        if len(pending) == 500:
            TariffItem.objects.bulk_create(pending)
            pending.clear()
    if pending:
        TariffItem.objects.bulk_create(pending)
    b.save(update_fields=["rows", "usable"])
    board.add(TariffFile, book=b, payload=gzip.compress(raw, compresslevel=4, mtime=0))
    return b
