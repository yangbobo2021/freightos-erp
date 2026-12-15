# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Recognize labelled parties, goods, house references and shipment commitments."""

import re
from dataclasses import replace
from datetime import date

from .profile import negated

LABEL = r"(?:(?P<notify>notify(?: party)?|通知人)|(?P<shipper>shipper|发货人|托运人)|(?P<consignee>consignee|收货人)|(?P<goods>commodity|description of goods|goods|货物名称|品名|货名)|(?P<hbl>(?:h/?b/?l|h/?awb)(?:\s*(?:no\.?|number))?|分提单号|分运单号|分单号))"
TAG = re.compile(rf"(?<![a-zA-Z]){LABEL}(?:\s*[:=#]\s*|\s+)", re.I)
END = re.compile(
    r"[;|。]|,\s*(?=[A-Za-z\u4e00-\u9fff ]{1,25}\s*[:=])|"
    r"\s+(?=(?:件数|体积|毛重|箱数|货好|品名|货名|(?:gross weight|gross wt|packages|volume|incoterms?|shipper|consignee)\b))",
    re.I,
)
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9./_-]*")
READY = r"货好(?:日期|时间|日)?|备货日期|(?:cargo\s+)?ready(?:\s+on|\s+date)?"
ARRIVE = r"最迟(?:到达|送达|交付)?(?:日期|时间)?|不晚于|到达期限|最晚(?:到达|送达|交付)?(?:日期|时间)?|交付日(?:期)?|到货期限|到货日期|arriv(?:e|al)\s+by|deliver(?:y)?\s+by|(?:delivery|arrival)\s+(?:date|deadline|due)|must\s+arrive(?:\s+on)?"
CALENDAR = r"(20[0-9]{2})[-年/.]([0-9]{1,2})[-月/.]([0-9]{1,2})日?(?![0-9])"
CHANGE = re.compile(
    r"\s{0,16}[,;]?\s{0,16}(?:变更为|改成|改为|更正为|调整为|推迟至|提前至|changed to|corrected to|updated to|revised to)\s{0,16}[:=]?\s{0,16}"
    + CALENDAR,
    re.I,
)
DATE = re.compile(
    rf"(?<![A-Za-z])(?:(?P<ready_on>{READY})|(?P<deliver_by>{ARRIVE}))"
    r"\s{0,16}(?:为|是|改为|调整为|is)?\s{0,16}[:=]?\s{0,16}" + CALENDAR,
    re.I,
)
OTHER_DUE = re.compile(
    r"(?:付款|开票|报价|截单|截关|取货|提货|装运|回信|回复|答复|发票|缴款|结算|付清|还款|寄出|资金|清关|出发|备货|货好|提单|报关)[日时间期须应要]*\s*$"
)
NO_DELIVERY = re.compile(
    r"^\s*(?:付[款清]|支付|报价|交费|回信|回复|答复|截关|完成付款|发货|离港|出发|安排提货|提货|取货|货好|出运)"
)
INVALID_VALUE = re.compile(r"^(?:n/?a|tbd|none|unknown|待定|未定|待补|无|[?#-]+)$", re.I)


def deadlines(line):
    for m in DATE.finditer(line.text):
        if negated(line.text, m):
            continue
        if m["deliver_by"] and (
            OTHER_DUE.search(line.text[max(0, m.start() - 24) : m.start()])
            or NO_DELIVERY.match(line.text[m.end() : m.end() + 22])
        ):
            continue
        try:
            day = date(int(m[3]), int(m[4]), int(m[5]))
        except ValueError:
            continue
        key = "ready_on" if m["ready_on"] else "deliver_by"
        line.emit(key, day.isoformat(), *m.span())
        pos = m.end()
        while change := CHANGE.match(line.text, pos):
            pos = change.end()
            try:
                revised = date(*map(int, change.groups()))
            except ValueError:
                break
            line.emit(key, revised.isoformat(), *change.span())


def read(line):
    masked = None
    after = 0
    for match in TAG.finditer(line.text):
        if match.start() < after:
            continue
        key = match.lastgroup
        a = match.end()
        if key == "goods" and match[0].strip().lower() == "goods" and match.start() > 0:
            if not re.search(r"[;|,]\s*$", line.text[max(0, match.start() - 10) : match.start()]):
                continue
        if key == "hbl":
            ref = REF.match(line.text, a)
            if not ref or ref.end() - a > 48:
                continue
            value = ref[0].rstrip("./")
        else:
            # Do not cut a long label to fit a field. Keep it in the original for review.
            tail = line.text[a : a + 232]
            stop = END.search(tail)
            value = tail[: stop.start() if stop else None].strip()
            if value.endswith(","):
                value = value[:-1].rstrip()
        if not value or INVALID_VALUE.fullmatch(value) or negated(line.text, match):
            continue
        end = a + len(value)
        if key in ("shipper", "consignee", "notify", "hbl"):
            if masked is None:
                masked = list(line.text)
            masked[a:end] = "|" * (end - a)
            after = end
        if key != "notify":
            line.emit(key, value, match.start(), end)
    if masked:
        line = replace(line, text="".join(masked))
    deadlines(line)
    return line
