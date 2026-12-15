# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep each proof separate. Never borrow a missing field from an adjacent row or file."""

import csv
import re
from datetime import datetime
from unicodedata import normalize

from .reading import REPLY

FIELDS = {
    "receipt": (
        "签收凭单",
        "签收凭单号",
        "签收单号",
        "回单号",
        "凭单号",
        "回执号",
        "pod number",
        "pod no",
        "pod ref",
        "receipt",
        "receipt no",
        "receipt number",
        "delivery receipt",
        "delivery receipt number",
    ),
    "order": (
        "承运委托号",
        "委托号",
        "承运委托编号",
        "carrier order",
        "carrier order no",
        "carrier order number",
        "order no",
        "order number",
    ),
    "tracking": (
        "追踪号",
        "跟踪号",
        "承运跟踪号",
        "tracking",
        "tracking no",
        "tracking number",
        "consignment ref",
    ),
    "shipment": (
        "单票号",
        "业务号",
        "工作号",
        "单票编号",
        "job",
        "job number",
        "shipment",
        "shipment number",
        "shipment no",
    ),
    "person": (
        "签收人",
        "收件人签名",
        "实收人",
        "接收人",
        "signed by",
        "received by",
        "recipient",
        "signer",
    ),
    "at": (
        "签收时间",
        "签收时刻",
        "实收时间",
        "交付时间",
        "signed at",
        "received at",
        "delivered at",
        "delivery time",
        "actual delivery",
    ),
    "pieces": (
        "实收",
        "实收件数",
        "签收件数",
        "实收数量",
        "交接件数",
        "pieces",
        "pieces received",
        "received pieces",
        "pcs",
        "delivered pieces",
    ),
}
LABELS = {label: key for key, labels in FIELDS.items() for label in labels}
REQUIRED = ("receipt", "person", "at", "pieces")
REFERENCES = ("order", "tracking", "shipment")
UNSAFE = re.compile(
    r"短少|残损|破损|货损|遗失|未交|失败|作废|未签|未收|拒收|拒签|退货|取消|撤销|撤回|预计|计划|待签|待确认|待核|应签|模拟|模板|示例|样表|样例|是否|请勿|暂勿|尚未|未能|没有签|并未|有误|更正中"
    r"|\b(?:damage[ds]?|short(?:ages?)?|missing|refus(?:e[ds]?|al)|reject(?:ed)?|return(?:ed)?|lost|undelivered|failed|cancel(?:l?ed|lation)?|void(?:ed)?|withdrawn|never|not|unsigned|unconfirmed|pending|plan(?:ned)?|expect(?:ed)?|estimate[ds]?|if|might|scheduled|template|example|specimen|sample|draft|awaiting|tbc|tba|tbd|unsuccessful)\b"
    r"|n['’]t\b|[?？]|不成立|不生效|不一致|勿用|请忽略|请撤|无签收|未送达|尚待|待补|待定|暂缓|疑似|损坏|异常"
    r"|\b(?:ignore|disregard|invalid|unverified|incomplete|tentative|erroneous|unsent|withheld|cancelled|recalled|rescheduled|delayed|provisional|proposed)\b"
    r"|(?:拟|将|应)由|待交付|尚无|即将|(?:准备|需要|应该|即将|将要)(?:交付|签收|收货)"
    r"|\b(?:will|shall|should|to|must|would|could|may)\s+(?:be\s+)?(?:sign(?:ed)?|deliver(?:ed)?|receiv(?:e|ed))\b"
    r"|\bno\s+(?:actual\s+)?(?:signature|delivery|handover|receipt|confirmation)\b",
    re.I,
)
COVER = re.compile(
    r"(?:(?:请)?(?:查收|查看|参阅)?附件(?:中的|内的|上)?(?:派送|签收|送货)?回单|(?:签收)?回单(?:请)?(?:见|详见)附件"
    r"|(?:please\s+)?(?:see|find)\s+(?:the\s+)?attached\s+(?:signed\s+)?(?:delivery receipt|proof of delivery|pod)s?"
    r"|(?:delivery receipt|proof of delivery|pod)s?\s+attached)[.。!！]?",
    re.I,
)
WHEN = re.compile(
    r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-](?:0\d|1[0-4]):[0-5]\d)"
)
COUNT = re.compile(r"([1-9]\d{0,8})\s*(?:件|pcs?\.?|pieces?)?", re.I)
COPY = re.compile(
    r"[,，]\s*(?:抄送|副本至|转发给|copy\s+to\b|copied\s+to\b|cc\b)\s*[:：]?\s*\S", re.I
)
CHOICES = re.compile(r"[/&|、;；]|(?:或|以及)|\b(?:and|or|versus|via)\b", re.I)
MAX_ROWS = 100
MAX_BLOCK = 6000


def parse(key, value):
    raw = " ".join(normalize("NFKC", value).split())
    if (
        not raw
        or raw.casefold()
        in ("n/a", "tba", "tbc", "none", "unknown", "null", "待定", "未知", "-", "无")
        or not raw.isprintable()
        or len(raw) > (200 if key == "person" else 120)
    ):
        return
    if key == "at":
        if (
            WHEN.fullmatch(raw)
            and not raw.endswith("-00:00")
            and not re.search(r"[+-]14:(?!00)", raw)
        ):
            try:
                stamp = datetime.fromisoformat(raw)
                if 1900 <= stamp.year <= 9998:
                    return stamp.isoformat()
            except ValueError:
                pass
        return
    if key == "pieces":
        if m := COUNT.fullmatch(raw):
            return int(m[1])
        return
    if key == "person":
        if not CHOICES.search(raw) and not COPY.search(raw) and any(x.isalpha() for x in raw):
            return raw
        return
    if any(x.isalnum() for x in raw):
        return raw.upper()


def label(value):
    return LABELS.get(" ".join(normalize("NFKC", value).strip(" #.").casefold().split()))


def proof(section, lines, entries, warnings, *, table=False):
    values, marks = {}, {}
    first = lines[0][0]
    issues = set(warnings)
    for field, raw, n, quote in entries:
        if not field or not raw.strip():
            continue
        if field == "person" and (cc := COPY.search(raw)):
            # Keep the entire source line for review. Never append a cc address
            # to the name or use it as a replacement for an absent signature.
            raw = raw[: cc.start()].rstrip()
        found = parse(field, raw)
        if found is None:
            issues.add("invalid:" + field)
            continue
        if field in values and found != values[field]:
            issues.add("conflict:" + field)
            continue
        values[field] = found
        marks[field] = dict(raw=raw, section=section, line=n, quote=quote)
    if any(UNSAFE.search(text) for n, text in lines):
        issues.add("caution")
    if sum(len(text) + 1 for n, text in lines) > MAX_BLOCK:
        issues.add("long")
    return dict(
        key=f"{section}.{first}",
        section=section,
        line=first,
        end=lines[-1][0],
        table=table,
        values=values,
        marks=marks,
        issues=sorted(issues),
        lines=[dict(line=n, quote=text) for n, text in lines],
    )


def cells(text, separator):
    if separator == "  ":
        return re.split("  +", text)
    try:
        return next(csv.reader([text], delimiter=separator, strict=True, skipinitialspace=True))
    except (StopIteration, csv.Error):
        return []


def header(text):
    for separator in (",", "\t", "|", ";", "  "):
        if separator in text:
            columns = [label(v) for v in cells(text, separator)]
            if len(set(columns) - {None}) >= 3 and set(columns).intersection(REQUIRED):
                return separator, columns


def block(section, lines, issues):
    entries = []
    for n, text in lines:
        for pair in re.split(r"[;；|]", text):
            m = re.fullmatch(r"\s*([^:：=]{1,48}?)\s*[:：=]\s*(.+?)\s*", pair)
            if m and (key := label(m[1])):
                entries.append((key, m[2], n, text))
    return proof(section, lines, entries, issues)


def records(section, lines, issues):
    group = []
    table = None
    for n, text in lines:
        if next_table := header(text):
            if group:
                yield block(section, group, issues)
                group = []
            table = (*next_table, issues | ({"caution"} if UNSAFE.search(text) else set()))
        elif re.fullmatch(r"[-=_*]{3,}", text.strip()):
            if group:
                yield block(section, group, issues)
                group = []
            table = None
        elif table:
            sep, columns, warnings = table
            values = cells(text, sep)
            entries = [(field, raw, n, text) for field, raw in zip(columns, values, strict=False)]
            flags = warnings if len(values) == len(columns) else warnings | {"columns"}
            yield proof(section, [(n, text)], entries, flags, table=True)
        else:
            group.append((n, text))
    if group:
        yield block(section, group, issues)


def inspect(sections):
    rows, flags = [], set()
    envelope = set()
    for index, section in enumerate(sections):
        if section["kind"] == "unread":
            flags.add("unread")
            continue
        if section["kind"] == "subject":
            if UNSAFE.search(section["text"]):
                envelope.add("caution")
            continue
        issues = set()
        if section.get("truncated"):
            issues.add("truncated")
            flags.add("truncated")
        if section.get("engine"):
            flags.add("scan")
        lines = []
        for n, text in enumerate(section["text"].splitlines(), 1):
            line = normalize("NFKC", text).strip()
            if REPLY.search(line):
                flags.add("quoted")
                break
            if line.startswith(">"):
                flags.add("quoted")
                continue
            if line:
                lines.append((n, text))
        for row in records(index, lines, issues):
            if (
                not row["table"]
                and not row["marks"]
                and not any("invalid:" in x for x in row["issues"])
            ):
                if "caution" in row["issues"]:
                    envelope.add("caution")
                if (
                    section["kind"] == "body"
                    and len(lines) == 1
                    and COVER.fullmatch(lines[0][1].strip())
                ):
                    continue
                if not any(
                    re.search(
                        r"签收|实收|回单|凭单|交接|\b(?:delivery|receipt|signed|delivered|received|tracking)\b",
                        x["quote"],
                        re.I,
                    )
                    for x in row["lines"]
                ):
                    continue
            if len(rows) == MAX_ROWS:
                flags.add("overflow")
                envelope.add("overflow")
                break
            rows.append(row)
    for row in rows:
        row["issues"] = sorted(set(row["issues"]) | envelope)
    return rows, sorted(flags | envelope)
