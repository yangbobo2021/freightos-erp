# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build one office-scoped draft proposal using the report's exact current drill-down."""

from collections import defaultdict
from decimal import Decimal
from itertools import batched

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ...access import FINANCE, Conflict, require
from ...billing import receivables as ar
from ...billing.runs import parse
from ...localization import message as localized
from ...metrics.engine import evaluate
from ...metrics.views import validated
from ...money import formatted
from ..engine import digest, native
from . import history


class Source(serializers.Serializer):
    scope = serializers.DictField(
        child=serializers.CharField(max_length=320, allow_blank=True, trim_whitespace=False)
    )
    digest = serializers.RegexField("^[a-f0-9]{64}$")
    lang = serializers.ChoiceField(choices=("en", "zh"), default="zh")


def propose(req):
    from ..actions import persist

    require(req, FINANCE)
    data = parse(Source, req.data).validated_data
    inputs = dict(lang=data["lang"], scope=data["scope"], reader=[req.member.pk, req.member.role])
    result = analyze(req, inputs, expected=data["digest"])
    return persist(req, result)


def collect(req, inputs, expected):
    from ...metrics.query import TRANSPORT_KEYS

    params = inputs["scope"]
    if params.get("report") != "billflow" or set(params) & TRANSPORT_KEYS:
        raise ValidationError("请从签收与应收开立报表重新选择分析范围。")
    query = validated(req, params)
    if params != {**query.scope(), **query.selection()}:
        raise ValidationError("请从签收与应收开立报表重新选择分析范围。")
    # The reader in a report fingerprint is the original report owner. During
    # handover the live user's authority is checked independently above.
    query.reader = tuple(inputs["reader"])
    sources = []

    def take(row):
        if row.values["pending"] and len(sources) < ar.MAX_PAGE_LINES:
            sources.append(row)

    report = evaluate(req.workspace, query, dict(limit=1), on_selected=take)
    if expected and expected != report["digest"]:
        raise Conflict("数据或筛选条件已变化，请重新核对。")
    n = int(report["selected"]["measures"]["pending"]["value"])
    if n > ar.MAX_PAGE_LINES:
        raise ValidationError(
            localized(
                "选中了 {0} 笔签收待开费用，一次最多研判 {1} 笔。请按客户、进度或期间缩小范围。",
                n,
                ar.MAX_PAGE_LINES,
            )
        )
    if n != len(sources):
        raise Conflict()
    if not n and expected:
        raise ValidationError("当前明细中没有已签收待开费用。")
    return report, sources


def total(rows):
    sums = defaultdict(Decimal)
    for row in rows:
        sums[row["currency"]] += Decimal(row["amount"])
    return [dict(currency=k, amount=formatted(v, k)) for k, v in sorted(sums.items())]


def groups(items, accounts, method):
    """Split a proposal without ever crossing identity, address or native currency."""
    bundles = defaultdict(list)
    for row in items:
        index = row.get("account")
        if index is None:
            continue
        split = (
            method == "job"
            or method == "observed"
            and accounts[index]["history"]["tendency"] != "account"
        )
        shipment = row["shipment"]["id"] if split else None
        bundles[(index, shipment)].append(row["id"])
    return [list(part) for ids in bundles.values() for part in batched(ids, ar.LINES)]


def alternatives(items, accounts):
    actions = []
    for method in ("observed", "job", "account"):
        parts = groups(items, accounts, method)
        if not parts or any(a["groups"] == parts for a in actions):
            continue
        actions.append(
            dict(key=method, type="prebill", code=method, groups=parts, recommended=not actions)
        )
    return actions


def identify(req, sources, today):
    ids = [r.source.pk for r in sources if not r.source.bill_id]
    scope = parse(ar.Scope, dict(milestone="delivered")).validated_data
    candidates = ar.assemble(req, scope, ar.visible(req.workspace, scope), ids, 1, len(ids))
    headers = {}
    line = {}
    for document in candidates["documents"]:
        account = {k: v for k, v in document.items() if k not in {"key", "rows", "amount"}}
        identity = history.key(account)
        headers[identity] = account
        for row in document["rows"]:
            line[row["id"]] = (identity, row)
    distributions = history.distributions(req.workspace, headers, today)
    accounts = [dict(v, history=distributions[k]) for k, v in headers.items()]
    positions = {k: i for i, k in enumerate(headers)}
    blocked = {b["id"]: b for b in candidates["blocked"]}
    items = []
    for r in sources:
        c = r.source
        span = r.values["wait_days"]
        item = dict(
            id=c.pk,
            number=c.number,
            version=c.version,
            party=c.party,
            currency=c.currency,
            amount=formatted(c.amount, c.currency),
            item=c.item,
            delivered=str(c.delivery),
            days=span,
            phase=r.dims["billing_phase"][0],
            shipment=dict(id=c.shipment_id, number=r.dims["job"][1]),
        )
        if c.bill_id:
            item["bill"] = dict(
                id=c.bill_id,
                number=c.bill_number,
                edition=c.edition,
                proposed=formatted(c.proposed, c.currency),
                preparer=c.preparer_name,
                reviewer=c.reviewer_name,
            )
        elif c.pk not in line:
            denied = blocked.get(c.pk)
            item["blocked"] = denied["reason"] if denied else "ineligible"
            item["source"] = denied and denied["source"]
        else:
            key, detail = line[c.pk]
            baseline = distributions[key]["median_days"]
            item.update(
                detail,
                account=positions[key],
                delta=span - baseline if baseline is not None else None,
            )
        items.append(item)
    # Waiting time is comparable across currencies. Gross amounts aren't.
    items.sort(key=lambda r: (-r["days"], r["id"]))
    return candidates["office"], accounts, items


def analyze(req, inputs, expected=None):
    require(req, FINANCE)
    report, rows = collect(req, inputs, expected)
    ws = req.workspace
    today = timezone.localdate()
    office, accounts, items = identify(req, rows, today)
    ready = [i for i in items if "account" in i]
    actions = alternatives(ready, accounts)
    data = native(
        dict(
            day=today,
            engine="portfold/prebill-1",
            office=office,
            report=dict(
                digest=report["digest"],
                selected=report["selected"]["count"],
                segment=report["selected_label"],
                sheet=report["finance"]["basis"],
                amount=report["selected"]["measures"]["unbilled"]["value"],
            ),
            totals=total(items),
            ready=total(ready),
            eligible=len(ready),
            linked=sum("bill" in item for item in items),
            blocked=sum("blocked" in item for item in items),
            actions=actions,
            accounts=accounts,
            items=items,
            history=dict(days=history.DAYS, cap=history.CAP, minimum=history.MINIMUM),
        )
    )
    title = (
        f"Delivered AR · {len(items)} unbilled · {len(ready)} ready for drafts"
        if inputs["lang"] == "en"
        else f"签收待开 {len(items)} 笔 · 可制单 {len(ready)} 笔"
    )
    return dict(
        kind="prebill",
        state="review" if actions else "reference",
        priced=True,
        title=title,
        instruction="",
        inputs=inputs,
        brief=data,
        customer_id=accounts[0]["customer"]
        if accounts
        and all(
            "account" in i and accounts[i["account"]]["customer"] == accounts[0]["customer"]
            for i in items
        )
        else None,
        signature=digest([ws.pk, ws.version, inputs, title, data]),
        shipment=None,
        enquiry=None,
    )
