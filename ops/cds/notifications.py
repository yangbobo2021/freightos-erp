# SPDX-FileCopyrightText: 2026 yangbobo2021
"""WCO RES event parsing and local routing, independent of filenames and delivery order."""

import re
from datetime import UTC, datetime

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from . import schemas
from .schemas import child, nodes, read

CODES = {
    "01": ("DMSACC", "正式受理|Acceptance", "accepted"),
    "02": ("DMSRCV", "报文登记|Registration", "registered"),
    "03": ("DMSREJ", "报文被退回|Rejection", "refused"),
    "05": ("DMSCTL", "查验通知|Inspection", "held"),
    "06": ("DMSDOC", "要求单证|Documents requested", "query"),
    "07": ("DMSRES", "已更改申报，需对照|Reconcile correction", "held"),
    "08": ("DMSROG", "货物放行|Release of goods", "released"),
    "09": ("DMSCLE", "完成清关|Cleared", "cleared"),
    "10": ("DMSINV", "撤销|Invalidated", "cancelled"),
    "11": ("DMSREQ", "附加报文结果|Additional message result", "advice"),
    "13": ("DMSTAX", "核对税费|Check assessment", "advice"),
    "14": ("DMSCPI", "账户余额不足|Insufficient funds", "advice"),
    "15": ("DMSCPR", "账户余额提醒|Funds reminder", "advice"),
    "16": ("DMSEOG", "出口离境结果|Exit result", "advice"),
    "17": ("DMSEXT", "人工办理|Manual handling", "held"),
    "18": ("DMSGER", "未收离境结果|Exit result missing", "advice"),
    "50": ("DMSALV", "延迟清关|Clearance delayed", "held"),
    "51": ("DMSQRY", "待答询|Query", "query"),
}


def stamp(raw):
    ensure(re.fullmatch(r"[0-9]{14}(?:Z|[+-][0-9]{2}:?[0-9]{2})", raw), "回执时刻须有时区。")
    try:
        dt = datetime.strptime(raw, "%Y%m%d%H%M%S%z").astimezone(UTC)
    except (OverflowError, ValueError) as exc:
        raise ValidationError("回执时刻无效。") from exc
    ensure(1900 <= dt.year <= 9998, "回执日期超出范围。")
    return dt


def part(resp):
    code = read(resp, "FunctionCode")
    ensure(code in CODES, "未知回执代码，须另行核实。")
    date = child(resp, "IssueDateTime/DateTimeString")
    ensure(date.get("formatCode") == "304", "请核实回执日期格式。")
    at = stamp((date.text or "").strip())
    declarations = nodes(resp, "Declaration")
    matching = [d for d in declarations if nodes(d, "FunctionalReferenceID")]
    ensure(len(matching) == 1 and (len(declarations) == 1 or code == "07"), "请核对外部申报标识。")
    declaration = matching[0]
    amendments = []
    for mod in nodes(resp, "Amendment"):
        amendments.append(
            [
                dict(
                    section=read(p, "DocumentSectionCode", False),
                    tag=read(p, "TagID", False),
                    sequence=read(p, "SequenceNumeric", False),
                )
                for p in nodes(mod, "Pointer")[:40]
            ]
        )
    edition = read(declaration, "VersionID", False) or "0"
    ensure(edition.isascii() and edition.isdigit() and len(edition) <= 9, "请核实外部申报版本。")
    msg = read(resp, "FunctionalReferenceID")
    ensure(len(msg) <= 120, "原始通知编号过长。")
    errors = []
    for err in nodes(resp, "Error"):
        pointers = []
        for p in nodes(err, "Pointer"):
            pointers.append(
                "/".join(
                    filter(
                        None,
                        (
                            read(p, "DocumentSectionCode", False),
                            read(p, "SequenceNumeric", False),
                            read(p, "TagID", False),
                        ),
                    )
                )
            )
        errors.append(dict(code=read(err, "ValidationCode", False), fields=pointers[:20]))
    return dict(
        code=code,
        symbol=CODES[code][0],
        issued=at.isoformat(),
        message=msg,
        lrn=read(declaration, "FunctionalReferenceID"),
        mrn=read(declaration, "ID", False),
        edition=int(edition),
        errors=errors[:60],
        amendments=amendments[:80],
    )


def inspect(xml, m):
    tree = schemas.parse(xml)
    ensure(
        tree.tag == "{" + schemas.META + "}MetaData" and read(tree, "WCOTypeName") == "RES",
        "非 CDS 正式 RES 报文。",
    )
    schemas.validate(tree, m.api_version, True)
    results = nodes(tree, "Response")
    ensure(0 < len(results) <= 250 and not nodes(tree, "Declaration"), "请核实响应数量。")
    parts = []
    ids = set()
    for r in results:
        ensure(r.tag == "{" + schemas.RES + "}Response", "通知类型或命名空间不符。")
        p = part(r)
        ensure(p["lrn"] == m.lrn, "通知与本地申报号 LRN 不符。")
        ensure(
            len(p["mrn"]) <= 120
            and (not m.filing.authority_ref or not p["mrn"] or p["mrn"] == m.filing.authority_ref),
            "通知 MRN 与官方受理号不符。",
        )
        ensure(
            not p["errors"] or p["code"] not in ("01", "08", "09"), "肯定答复含错误，请人工核实。"
        )
        ensure(
            p["code"] not in ("16", "18") or m.filing.entry.flow == "export",
            "出口通知与申报方向不符。",
        )
        ensure(p["message"] not in ids, "单份通知出现重复外部消息。")
        at = datetime.fromisoformat(p["issued"])
        ensure(
            m.started_at.replace(microsecond=0) <= at <= timezone.now(),
            "回执时刻早于本次递交或晚于当前时间。",
        )
        ids.add(p["message"])
        parts.append(p)
    return sorted(parts, key=lambda p: (p["issued"], p["edition"]))


def target(f, part):
    kind = CODES[part["code"]][2]
    if kind == "cleared" and f.state != "released":
        return "combined"
    return kind
