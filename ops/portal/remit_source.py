# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read labelled customer remittances. Never interpret a sender's text as a bank entry."""

import csv
import hashlib
import re
import unicodedata
from datetime import date
from decimal import Decimal
from pathlib import Path

from rest_framework.exceptions import ValidationError

from ..files import MAX_TEXT, limited, parse_email, read_file
from ..notices.reading import REPLY

# Reference codes stay literal. Currency symbols and day-first dates are ambiguous.
LABELS = {
    "reference": r"(?:payment|remittance|transfer|bank)\s*(?:ref(?:erence)?\.?|no\.?|id)|(?:付款|支付|转账|汇款)(?:参考号?|编号|流水号?)",
    "sender": r"paid by|payer|remitter|付款(?:人|方|单位)|汇款(?:人|方|单位)",
    "paid_on": r"paid on|(?:transfer|payment|remittance) date|(?:付款|支付|汇款|转账)(?:日(?:期)?|时间)",
    "currency": r"currency|ccy|币种|货币",
    "amount": r"amount (?:paid|remitted)|(?:payment |transfer |remittance )?(?:total(?: amount| paid)?|amount)|(?:付款|汇款|实付|转账)(?:总额|金额|合计)|支付金额|合计|总计",
    "customer": r"customer (?:no\.?|number|code)|客户(?:号|编号|编码)",
}
HEAD = re.compile(
    r"^(?:"
    + "|".join(f"(?P<{k}>{a})" for k, a in LABELS.items())
    + r")(?:\s*[:=#]\s*|\s+)(?P<value>\S.*)$",
    re.I,
)
INV = r"(?:invoice|inv\.?|bill)(?:\s+(?:number|no\.?|ref(?:erence)?))?|(?:账单|发票)(?:号|编号)?"
ROW = re.compile(
    r"^(?:" + INV + r")(?:\s*[:=#]\s*|\s+)(?P<code>[^\s,;:=]+)(?:\s*[:=,;]\s*|\s+)(?P<amount>.+)$",
    re.I,
)
TABLE = re.compile(
    r"^(?:"
    + INV
    + r")[\s,;|]+(?:(?:currency|ccy|币种)[\s,;|]+)?(?:amount(?: paid)?|allocation|paid|金额|付款金额|分配(?:金额|额))$",
    re.I,
)
WARNING = re.compile(
    r"未付|待付|计划|拟付|待确认|预计|退款|手续费|冲回|作废|[?？]|\b(?:fee|fees|pending|scheduled|unpaid|not paid|reversed|subject to|proposed|estimate|planned|will|refund|cancelled)\b",
    re.I,
)
MONEY = re.compile(
    r"(?:(?P<ccy>[A-Z]{3})\s*)?(?P<n>(?:\d{1,3}(?:,\d{3}){1,5}\.\d{1,3}|\d{1,16}(?:\.\d{1,3})?))(?:\s*(?P<suffix>[A-Z]{3}))?",
    re.I | re.ASCII,
)
MAX_ROWS = 100


def collect(req):
    text = req.data.get("body") or ""
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise ValidationError("请限制付款来件在六万字内。")
    if req.FILES:
        if text.strip() or len(req.FILES) != 1 or len(req.FILES.getlist("file")) != 1:
            raise ValidationError("请粘贴付款原文或上传一份原件。")
        upload = req.FILES["file"]
        raw = limited(upload)
        if len(upload.name) > 200:
            raise ValidationError("文件名不能超过 200 个字符。")
        name = re.sub(r"[\x00-\x1f]", "", Path(upload.name).name)
        if name.lower().endswith(".eml"):
            mail, files = parse_email(raw, subject_fallback=False)
            mime = "message/rfc822"
            sections = [("subject", mail["subject"]), ("body", mail["body"])]
            sections.extend((f["filename"], f["text"]) for f in files)
        else:
            item = read_file(name, raw)
            mime = item["mime"]
            sections = [(name, item["text"])]
    else:
        if not text.strip() or "\0" in text:
            raise ValidationError("请粘贴付款原文或上传一份原件。")
        raw = text.encode()
        name, mime, sections = "remittance.txt", "text/plain", [("body", text)]
    if sum(len(s) for _, s in sections) > MAX_TEXT:
        raise ValidationError("请限制付款来件在六万字内。")
    return dict(
        filename=name,
        data=raw,
        size=len(raw),
        mime=mime,
        checksum=hashlib.sha256(raw).hexdigest(),
        text="\n\n".join(s for _, s in sections),
    ), sections


def payment_day(value):
    # Accept unambiguous year-first dates. Never choose month-first vs day-first.
    for pattern in (
        r"(\d{4})-(\d{1,2})-(\d{1,2})",
        r"(\d{4})/(\d{1,2})/(\d{1,2})",
        r"(\d{4})年(\d{1,2})月(\d{1,2})日?",
        r"(\d{4})(\d{2})(\d{2})",
    ):
        if hit := re.fullmatch(pattern, value):
            return date(*map(int, hit.groups())).isoformat()
    raise ValueError(value)


def amount(text):
    m = MONEY.fullmatch(text)
    if not m or (m["ccy"] and m["suffix"]):
        return None
    return m["n"].replace(",", ""), (m["ccy"] or m["suffix"] or "").upper()


def table_line(line):
    if "," in line and not re.search(r"\s{2,}|\t", line):
        try:
            fields = next(csv.reader([line], strict=True, skipinitialspace=True))
        except csv.Error:
            return
    else:
        fields = re.split(r"\s{2,}|\s*[;|\t]\s*", line)
        if len(fields) == 1:
            fields = line.split()
    if len(fields) == 2:
        return fields[0].strip(), fields[1].strip()
    if len(fields) == 3 and re.fullmatch("[A-Za-z]{3}", fields[1].strip()):
        return fields[0].strip(), fields[1].strip() + " " + fields[2].strip()


def read(sections):
    marks = []
    choices = {k: {} for k in LABELS}
    flags = set()
    items = []

    def flag(key):
        flags.add(key)

    for i, (name, body) in enumerate(sections):
        if not body.strip():
            flag("unread")
        if len(body) >= MAX_TEXT:
            flag("limit")
        if name.lower().endswith((".pdf", ".xlsx")):
            flag("pages")
        quoted = table = False
        for n, raw in enumerate(body.splitlines(), 1):
            text = unicodedata.normalize("NFKC", raw).strip()
            if not text:
                table = False
                continue
            if REPLY.search(text):
                quoted = True
            if quoted or text.startswith(">"):
                flag("quoted")
                continue
            if len(text) > 640:
                flag("long")
                continue
            if len(marks) >= 360:
                raise ValidationError("付款来件标记过多，请拆分后核实。")
            if WARNING.search(text):
                flag("uncertain")
            where = dict(section=i, line=n, quote=raw[:800])

            def found(key, value, ref=""):
                marks.append(dict(**where, key=key, value=value, ref=ref))
                if key in choices:
                    index = Decimal(value) if key == "amount" else value
                    choices[key][index] = value

            if TABLE.fullmatch(text):
                table = True
                continue
            if hit := HEAD.fullmatch(text):
                table = False
                key = next(k for k in LABELS if hit[k] is not None)
                value = hit["value"].strip()
                if key == "amount":
                    pair = amount(value)
                    if not pair:
                        flag("invalid")
                        continue
                    value, code = pair
                    if code:
                        found("currency", code)
                if key == "paid_on":
                    try:
                        value = payment_day(value)
                    except ValueError:
                        flag("date")
                        continue
                if key == "currency":
                    if not re.fullmatch("[a-zA-Z]{3}", value):
                        flag("invalid")
                        continue
                    value = value.upper()
                found(key, value)
                continue
            invoice = ROW.fullmatch(text)
            if invoice:
                fields = invoice["code"], invoice["amount"]
            elif table:
                fields = table_line(text)
            else:
                if re.match(r"^(?:" + INV + r")(?:\s|[:#])", text, re.I):
                    flag("unread_line")
                continue
            if (
                not fields
                or not fields[0]
                or len(fields[0]) > 100
                or not (pair := amount(fields[1]))
            ):
                flag("unread_line")
                continue
            if len(items) >= MAX_ROWS:
                raise ValidationError("单笔付款最多核对一百张账单。")
            value, code = pair
            if code:
                found("currency", code)
            found("items", value, fields[0])
            items.append(dict(reference=fields[0], amount=value))
    proposed = {}
    for key, options in choices.items():
        if len(options) > 1:
            flag("conflict")
        proposed[key] = next(iter(options.values())) if len(options) == 1 else ""
    if not all(proposed[k] for k in LABELS if k != "customer") or not items:
        flag("missing")
    if (
        items
        and proposed["amount"]
        and sum(Decimal(x["amount"]) for x in items) != Decimal(proposed["amount"])
    ):
        flag("total")
    if len({x["reference"].casefold() for x in items}) != len(items):
        flag("duplicate")
    return dict(
        suggested={**proposed, "items": items},
        marks=marks,
        warnings=sorted(flags),
        sections=[dict(name=name, text=text) for name, text in sections],
    )
