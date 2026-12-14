# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review the exact original-currency drafts, then reproduce them under the office lock."""

from datetime import date

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ...access import FINANCE, Conflict, record_event, require
from ...billing import lock, runs
from ...billing import receivables as ar
from ...boards.forms import pair
from ...metrics.billflow import PHASES
from ..engine import digest


class Choice(serializers.Serializer):
    items = runs.Chosen(many=True, max_length=ar.MAX_PAGE_LINES, allow_empty=False)
    deferred = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=ar.MAX_CHARGE),
        max_length=ar.MAX_PAGE_LINES,
    )

    def validate(self, data):
        ids = [r["id"] for r in data["items"]] + data["deferred"]
        if len(ids) != len(set(ids)):
            raise ValidationError("同一费用不能重复入账。")
        return data


def preview(req, plan):
    from ..actions import recheck
    from ..referrals import authorize

    require(req, FINANCE)
    if plan.kind != "prebill":
        raise ValidationError("请从签收待开方案办理制单。")
    authorize(req, plan, "review")
    current = recheck(req, plan)
    choice = next(
        (a for a in current["brief"]["actions"] if a["key"] == req.data.get("choice")), None
    )
    if not choice:
        raise ValidationError("请选择可用的行动。")
    return prepare(req, plan, choice)


def prepare(req, plan, choice):
    require(req, FINANCE)
    data = runs.parse(Choice, req.data).validated_data
    items = {row["id"]: row["tax"] for row in data["items"]}
    pending = plan.brief
    eligible = {r["id"]: r for r in pending["items"] if "account" in r}
    if set(items).union(data["deferred"]) != eligible.keys():
        raise Conflict("请逐笔指定本次办理或留后处理的费用。")
    day = pending["day"]
    scope = runs.parse(ar.Scope, dict(milestone="delivered", issue_on=day, cutoff=day)).data
    lock.check(req, date.fromisoformat(day))
    scope = dict(scope, grouping=choice["key"], brief=plan.number)
    docs = []
    for ids in choice["groups"]:
        group = [eligible[i] for i in ids if i in items]
        if not group:
            continue
        account = pending["accounts"][group[0]["account"]]
        header = {k: v for k, v in account.items() if k != "history"}
        lines = [
            {
                k: r[k]
                for k in (
                    "id",
                    "number",
                    "version",
                    "amount",
                    "item",
                    "shipment",
                    "shipment_version",
                    "stage",
                    "created_on",
                )
            }
            for r in group
        ]
        docs.append(dict(**header, key=group[0]["id"], rows=lines))
    token = digest(
        [plan.signature, plan.pk, plan.version, req.member.pk, req.member.version, choice["key"]]
    )
    candidates = dict(
        office=pending["office"],
        token=token,
        scope=scope,
        documents=docs,
        count=len(eligible),
        blocked=[r for r in pending["items"] if "blocked" in r],
    )
    return runs.summarize(req, dict(token=token, items=items, submit=False), candidates)


def apply(req, plan, choice, reason):
    if not req.headers.get("Idempotency-Key"):
        raise ValidationError("请使用有效请求标识确认批量制单。")
    if not reason or len(reason) > 300 or req.data.get("checked") is not True:
        raise ValidationError("请核对抬头、原币金额、内含税及账期，并填写不超过 300 字的制单依据。")
    result = prepare(req, plan, choice)
    if result["digest"] != req.data.get("digest"):
        raise Conflict("制单预览已变化，请重新预览后确认。")
    run = runs.materialize(req, result, reason, True)
    record_event(
        req, run, "prepare", plan=plan.number, method=choice["key"], deferred=result["remaining"]
    )
    return dict(run=run)


def watch(data):
    """Compare live, human-readable charge evidence without displaying internal hashes."""
    entries = {}
    for r in data["items"]:
        invoice = r.get("bill") or {}
        proposal = invoice.get("number", "")
        if proposal:
            proposal += " · V" + str(invoice["edition"]) + " · " + invoice["proposed"]
        else:
            proposal = r.get("blocked", "")
        common = f"{r['currency']} {r['amount']} · {r['delivered']} · {r['party']}"
        if "account" in r:
            account = data["accounts"][r["account"]]
            prior = account["history"]
            common += " · " + account["address"] + " · " + account["due_on"]
            proposal = f"{prior['consolidated']}/{prior['count']}"
        entries[r["number"]] = dict(
            kind="charge",
            ref=r["number"],
            to=f"/charges/{r['id']}",
            alert=False,
            value=[
                " · ".join(filter(None, (common, name, proposal)))
                for name in pair(PHASES[r["phase"]])
            ],
            revision=r["version"],
        )
    return entries
