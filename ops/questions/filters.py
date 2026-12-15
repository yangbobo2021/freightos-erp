# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Turn explicit language into validated report arguments without resolving free text as code."""

import re
import unicodedata

from django.db.models import Q
from rest_framework.exceptions import ValidationError

from ..directory.validation import normalized
from ..metrics.definitions import dim
from ..models import CURRENCIES, Customer, Membership
from ..movement import EQUIPMENT
from ..teamwork.models import DeskTeam
from . import constraints, followups, intents, periods

CODES = frozenset(k for k, _ in CURRENCIES)
UNITS = frozenset(k for k, _ in EQUIPMENT)
SYMBOLS = {
    "人民币": "CNY",
    "美元": "USD",
    "欧元": "EUR",
    "日元": "JPY",
    "英镑": "GBP",
    "港币": "HKD",
    "加元": "CAD",
    "澳元": "AUD",
}
LANE = constraints.LANE
NATIVE = re.compile(
    r"原币|取消换算|(?:use |restore )?(?:native|original|source) currenc(?:y|ies)|no conversion",
    re.I,
)
CLEAR = re.compile(r"清除筛选|取消筛选|全部方式和方向|reset filters|all filters", re.I)
SET_GROUPS = {
    k: re.compile(intents.GROUP_PREFIX + "(?:" + v + ")", re.I) for k, v in intents.GROUPS.items()
}
CURRENCY_WORDS = re.compile(r"(?<![A-Z])([A-Z]{3})(?![A-Z])")


def cleaned(text):
    text = unicodedata.normalize("NFKC", text).strip()
    if not intents.QUOTED.search(text):
        text = constraints.PLAIN_CUSTOMER.sub(lambda m: '客户 "' + m[1].strip() + '"', text)
    return text


def currencies(text):
    values = set(CURRENCY_WORDS.findall(text)) & CODES
    values.update(v for k, v in SYMBOLS.items() if k in text)
    if "RMB" in text or "人民币" in text:
        values.add("CNY")
    values.update(
        x.upper()
        for x in re.findall(
            r"(?<![A-Za-z])(usd|cny|jpy|eur|gbp|aud|cad|hkd)(?![A-Za-z])", text, re.I
        )
    )
    return values


def single(items, q):
    choices = tuple(dict.fromkeys(items))
    if len(choices) > 1:
        raise ValidationError(
            q.t(
                "同一条件出现多个值，请分别查询或按该维度分组。",
                "Multiple values for one filter. Ask separately or group by that dimension.",
            )
        )
    return choices[0] if choices else ""


def strip_groups(text):
    for phrase in sorted(SET_GROUPS.values(), key=lambda p: -len(p.pattern)):
        text = phrase.sub(" ", text)
    return text


def customer_ids(q, name):
    needle = normalized(name)
    records = Customer.objects.filter(
        Q(name__iexact=name)
        | Q(local_name__iexact=name)
        | Q(number__iexact=name)
        | Q(directory_terms__icontains=name),
        workspace=q.ws,
    ).only("pk", "name", "local_name", "number", "aliases")
    hits = []
    for record in records.iterator(chunk_size=100):
        if any(
            normalized(v) == needle
            for v in (record.number, record.name, record.local_name, *record.aliases)
        ):
            hits.append(record.pk)
            if len(hits) > 1:
                break
    return hits


def named_caption(q, key, value):
    if not str(value).isascii() or not str(value).isdecimal() or len(str(value)) > 18:
        return value
    sources = {
        "customer": (Customer, "name"),
        "owner": (Membership, "user__username"),
        "team": (DeskTeam, "name"),
    }
    if key not in sources:
        return value
    model, column = sources[key]
    return (
        model.objects.filter(workspace=q.ws, pk=value).values_list(column, flat=True).first()
        or value
    )


def attributes(q, text):
    selections = {}
    for kind, name in intents.QUOTED.findall(text):
        name = name.strip()
        if not name:
            raise ValidationError(q.t("请填写名称。", "Specify a name."))
        key = kind.casefold()
        if key in ("客户", "customer", "client"):
            matches = customer_ids(q, name)
            if len(matches) != 1:
                raise ValidationError(
                    q.t(
                        "未能唯一确定这家客户，请使用完整名称或客户编号。",
                        "Use one exact customer name or customer number.",
                    )
                )
            column = "customer"
            value = str(matches[0])
        elif key in ("负责人", "经办人", "owner", "团队", "team"):
            if key in ("团队", "team"):
                column = "team"
                rows = DeskTeam.objects.filter(workspace=q.ws, name__iexact=name)
            else:
                column = "owner"
                rows = Membership.objects.filter(workspace=q.ws, user__username__iexact=name)
            ids = list(rows.values_list("pk", flat=True)[:2])
            if len(ids) != 1:
                raise ValidationError(
                    q.t(
                        "请填写本机构的完整团队名或负责人用户名。",
                        "Use an exact team name or owner username from this office.",
                    )
                )
            value = str(ids[0])
        elif key in ("船名", "vessel", "航次", "voyage"):
            column = "vessel" if key in ("船名", "vessel") else "voyage"
            value = dim(name)[0]
        elif key in ("承运人", "航司", "船公司", "carrier"):
            column = "carrier"
            value = dim(name)[0]
        else:
            column = "party"
            value = dim(name)[0]
        if column in selections and selections[column] != value:
            raise ValidationError(q.t("请一次指定一家单位。", "Select one name per dimension."))
        selections[column] = value
    return selections


def criteria(q, text, report, metric, group, old):
    markers = intents.QUOTED.sub(" ", text)
    markers, drop = followups.edits(markers)
    dates, undated = periods.recognize(q, markers, forward=report.future)
    base, places = constraints.locations(q, strip_groups(undated))
    constraints.remaining(q, intents.residual(base))
    old = old or {}
    keep = old.get("report") == report.key
    output = dict(report=report.key, metric=metric)
    if old.get("concept") and not CLEAR.search(markers):
        output["concept"] = old["concept"]
    if old.get("q") and not CLEAR.search(markers):
        output["q"] = old["q"]
    if keep and old.get("by"):
        output["by"] = old["by"]
    when = single(intents.matching(intents.BY, markers), q)
    if when:
        if report.key == "sailings":
            when = {"arrive": "arrival", "depart": "departure"}.get(when, when)
        output["by"] = when
    elif "by" not in output and report.key == "service":
        if metric in ("signed_pieces", "unquantified"):
            output["by"] = "deliver"
        elif metric == "undelivered":
            output["by"] = "arrive"
        elif metric in ("reduced", "delivery_review", "shortfall"):
            output["by"] = "created"
    if group:
        output["group"] = group
    elif old.get("group") in report.dimensions:
        output["group"] = old["group"]
    if re.search(r"最低|最少|升序|lowest|fewest|\basc\b", markers, re.I):
        output["sort"] = "low"
    elif not re.search(r"最多|最高|降序|highest|most|\bdesc\b", markers, re.I) and old.get("sort"):
        output["sort"] = old["sort"]
    if dates:
        output.update(dates)
    elif old.get("from_on") and old.get("through"):
        if old.get("grain"):
            output["grain"] = old["grain"]
        output.update(from_on=old["from_on"], through=old["through"])
    elif not report.future:
        output.update(from_on=str(q.day.replace(day=1)), through=str(q.day))
    conditions = {}
    if old and not CLEAR.search(markers):
        conditions = {k[2:]: v for k, v in old.items() if k.startswith("f_")}
    for field in drop:
        conditions.pop(field, None)
    selected = attributes(q, text)
    if constraints.MINE.search(base):
        mine = str(q.req.member.pk)
        if selected.get("owner", mine) != mine:
            raise ValidationError(q.t("请一次指定一名负责人。", "Select one owner at a time."))
        selected["owner"] = mine
    conditions.update(selected)
    if term := single([x.upper() for x in constraints.TERMS.findall(base)], q):
        conditions["incoterm"] = term
    for k, options in (
        ("mode", intents.MODES),
        ("direction", intents.DIRECTIONS),
        ("category", intents.CARGO),
    ):
        match = single(intents.matching(options, base), q)
        if match:
            if (
                k == "mode"
                and k not in report.dimensions
                and match == "air"
                and report.key in ("air", "flights")
            ):
                continue
            conditions[k] = match
    if re.search(r"进出口", base):
        raise ValidationError(
            q.t(
                "如需分开查看进出口，请指定进口、出口或按流向分组。",
                "Select import, export, or group by direction.",
            )
        )
    units = set(re.findall(r"(?<![A-Z0-9])([A-Z0-9]{2,10})(?![A-Z0-9])", base.upper())) & UNITS
    if key := single(sorted(units), q):
        conditions["equipment"] = key
    if places.get("mode"):
        if conditions.get("mode", "air") != "air":
            raise ValidationError(
                q.t(
                    "非空运请使用五位地点代码。", "Use five-character locations for non-air routes."
                )
            )
        if report.key in ("air", "flights"):
            places.pop("mode")
    conditions.update(places)
    followups.check(q, markers, drop, conditions)
    constraints.verify(q, conditions)
    if set(conditions) - set(report.dimensions):
        raise ValidationError(
            q.t(
                "该指标不支持所选筛选项，请清除筛选再试。",
                "Clear incompatible filters before changing to this measure.",
            )
        )
    output.update({"f_" + k: v for k, v in conditions.items()})
    currency = single(sorted(currencies(base)), q)
    if currency and not report.financial:
        raise ValidationError(
            q.t("该指标不按币种统计。", "This measure is not grouped by currency.")
        )
    if report.financial and (currency or old.get("currency")):
        output["currency"] = currency or old["currency"]
    if report.financial and old.get("valuation_on") and not NATIVE.search(markers):
        output["valuation_on"] = old["valuation_on"]
        if old.get("sheet"):
            output["sheet"] = old["sheet"]
    return output
