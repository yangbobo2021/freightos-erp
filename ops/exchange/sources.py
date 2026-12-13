# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Versioned sources. Rates are always expressed as units of the quote per one base."""

import csv
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal
from xml.etree.ElementTree import ParseError

import httpx
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from django.core import signing
from rest_framework.exceptions import ValidationError

from ..boards.freight import amount_text, ensure
from ..localization import message as localized
from ..regions import master_data

ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
HMRC = "https://www.trade-tariff.service.gov.uk/exchange_rates/monthly"
SALT = "ops.daily-reference.v1"
LIMIT = 250000
KINDS = {
    "customs": "关务估价|Customs",
    "accounting": "财务记账|Accounting",
    "planning": "预算报价|Planning",
    "reference": "行情参考|Reference only",
}
SOURCES = {
    "manual": "人工核实|Manual",
    "csv": "授权 CSV|Authorized CSV",
    "hmrc": "英国月表|HMRC monthly",
    "ecb": "欧洲央行日表|ECB daily",
}


def checksum(text):
    return hashlib.sha256(text.encode()).hexdigest()


def rates(rows, base):
    result = {base: "1"}
    currencies = master_data()["currencies"]
    for i, (cc, raw) in enumerate(rows, 1):
        name = cc.strip().upper()
        ensure(name in currencies, localized("第 {0} 条币种不在本期币种表。", i))
        v = str(raw).strip()
        ensure(
            re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,12})?", v) and Decimal(v) > 0,
            localized("{0} 汇率须为正数，最多十二位小数。", name),
        )
        value = amount_text(Decimal(v))
        ensure(result.get(name, value) == value, localized("{0} 存在冲突汇率。", name))
        result[name] = value
    ensure(len(result) > 1, "至少需要一项外币汇率。")
    return result


def moment(s):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except ValueError:
            pass
    raise ValidationError("月表日期格式无效。")


def read_csv(text, official=False):
    try:
        raw = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
        keys = [re.sub(r"[^a-z]", "", x.lower()) for x in next(raw)]
        ensure(len(set(keys)) == len(keys), "表头字段重复。")
        if official:
            names = {
                "currencycode": "currency",
                "currencyunitsper": "rate",
                "startdate": "start",
                "enddate": "end",
                "currencyunitsperpound": "rate",
                "currencyunitspergbp": "rate",
                "currencyunitspersterling": "rate",
                "unitsper": "rate",
                "exchangerate": "rate",
            }
            keys = [names.get(x, "") for x in keys]
            ensure(
                all(keys.count(k) == 1 for k in ("currency", "rate", "start", "end")),
                "请检查英国月表字段。",
            )
        else:
            ensure(sorted(keys) == ["currency", "rate"], "请使用 currency,rate 两列。")
        result = []
        dates = set()
        for line in raw:
            if not line:
                continue
            ensure(len(line) == len(keys), "列数不符。")
            row = dict(zip(keys, line, strict=True))
            if official:
                dates.add((moment(row["start"]), moment(row["end"])))
            result.append((row["currency"], row["rate"]))
        ensure(not official or len(dates) == 1, "月表存在多个适用期间，请分别核对。")
        return result, next(iter(dates), None)
    except (csv.Error, StopIteration, UnicodeError) as exc:
        raise ValidationError("无法完整解析汇率表。") from exc


def ecb(text):
    try:
        root = fromstring(text)
        days = root.findall(".//{*}Cube[@time]")
        ensure(len(days) == 1, "请检查日表日期。")
        at = date.fromisoformat(days[0].attrib["time"])
        rows = [(x.attrib["currency"], x.attrib["rate"]) for x in days[0].findall("{*}Cube")]
        return dict(
            series="ECB-REF",
            edition=str(at) + "-" + checksum(text)[:8],
            start=at,
            end=at,
            kind="reference",
            jurisdiction="",
            base="EUR",
            source=ECB,
            format="ecb",
            rates=rates(rows, "EUR"),
            original=text,
        )
    except (KeyError, ValueError, TypeError, ParseError, DefusedXmlException) as exc:
        raise ValidationError("参考日表的结构、日期或币种内容不符。") from exc


def fetch():
    buf = bytearray()
    try:
        with httpx.stream("GET", ECB, timeout=12, follow_redirects=False) as reply:
            reply.raise_for_status()
            for part in reply.iter_bytes(chunk_size=16384):
                buf.extend(part)
                ensure(len(buf) <= LIMIT, "返回的日表过大，请核对资料来源。")
        text = buf.decode("utf-8")
    except (httpx.HTTPError, UnicodeError) as exc:
        raise ValidationError("欧洲央行参考日表暂不可用。") from exc
    return ecb(text)


def ticket(req, d):
    return signing.dumps([req.workspace.pk, req.member.pk, d["original"]], salt=SALT, compress=True)


def unpack(req, token):
    try:
        workspace, user, text = signing.loads(token, salt=SALT, max_age=900)
    except (signing.BadSignature, ValueError, TypeError) as err:
        raise ValidationError("参考日表预览失效，请重新读取。") from err
    ensure(workspace == req.workspace.pk and user == req.member.pk, "请重新读取参考日表。")
    return ecb(text)
