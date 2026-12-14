# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Price-aware job review. A confirmation only creates an internal task."""

from decimal import Decimal

from django.utils import timezone

from ..access import COMMERCIAL, require
from ..metrics.drivers import ranked
from ..metrics.outcome import outcome
from ..models import Stage
from ..money import formatted


def current(request, job, code):
    require(request, COMMERCIAL)
    dossier = outcome(request, job.pk).get("financial") or {}
    account = dossier.get("currencies", {}).get(code)
    if account is None or not account["profit"]:
        return None
    p = account["profit"]
    info = account["explanation"]
    return dict(
        currency=code,
        quote=dossier["quote"] if info["quoted"] else None,
        quoted=p["quoted_profit"],
        profit=p["profit"],
        difference=p["profit_delta"],
        revenue=p["revenue"],
        cost=p["cost"],
        report=account["profit_report"],
        explanation=info,
    )


def flagged(result):
    return result is not None and (result["explanation"]["lower"] or result["explanation"]["loss"])


def message(r, code, en):
    if not r:
        return (
            code
            + " · "
            + (
                "No eligible figures in the selected currency."
                if en
                else "所选币种暂无可核对的金额。"
            )
        )
    summary = [code + " · " + ("Projected gross profit " if en else "预计业务毛利 ") + r["profit"]]
    if r["difference"] is not None:
        summary.append(
            ("Quote " if en else "报价毛利 ")
            + r["quoted"]
            + " · "
            + ("Change " if en else "差额 ")
            + r["difference"]
        )
    else:
        summary.append("No comparable quote in this currency." if en else "没有同币种成交报价。")
    for side, group in ranked(r["explanation"]):
        if side == "negative":
            if r["difference"] is not None:
                label = "Largest drag" if en else "毛利减少最多"
                value = group["change"]
            else:
                label = "Largest net cost" if en else "最大净成本项"
                value = group["contribution"]
            name = group["side"] if en else ("应收" if group["side"] == "AR" else "应付")
            summary.append(" · ".join((label, name, group["item"], value)))
    return "\n".join(summary)


def plan(request, job, inputs, data):
    from .engine import digest

    code = inputs["profit_currency"]
    result = current(request, job, code)
    alert = flagged(result)
    date = timezone.localdate().isoformat()
    key = "margin-" + code
    previous = next(
        (t for t in job.tasks.all() if t.source == "issue-" + key and not t.completed_at), None
    )
    title = ["核对单票计费凭据", "Check job billing evidence"]
    data.update(
        actions=[],
        draft="",
        performance=None,
        margin=result,
        summary=message(result, code, inputs["lang"] == "en"),
    )
    data["block"] = "clear"
    href = f"/shipments/{job.pk}?tab=results&currency={code}"
    data["_watch"][key] = dict(
        kind="margin",
        ref=code,
        to=href,
        value=[message(result, code, en) for en in (False, True)],
        revision=job.version,
        alert=bool(alert),
    )
    if result:
        for group in result["explanation"]["groups"]:
            for v in group["fees"]:
                bill = v["bill"]
                text = " · ".join(
                    part
                    for part in [
                        group["side"],
                        group["item"],
                        code,
                        v["net"],
                        bill and f"{bill['number']} v{bill['version']}",
                    ]
                    if part
                )
                data["_watch"]["fee-" + str(v["id"])] = dict(
                    kind="cost",
                    ref=v["number"],
                    to="/charges/" + str(v["id"]),
                    value=[text, text],
                    revision=v["version"],
                    alert=False,
                )
    if job.stage in Stage.terminal() or not alert and not previous:
        return
    action = dict(
        code=key,
        key=digest([job.pk, job.version, key, date, result]),
        type="followup",
        owner=None,
        tab="charges",
        title=title,
        notes=job.number
        + " · "
        + (
            "Check source documents against charge lines."
            if inputs["lang"] == "en"
            else "请核对费用行与原始计费凭据。"
        ),
        priority="high" if result and result["explanation"]["loss"] else "normal",
        task=previous.pk if previous else None,
        due_on=date,
        recommended=not previous,
    )
    data["actions"].append(action)
    data["block"] = "existing" if previous else ""


def outcome_check(request, p, job):
    before = p.brief["margin"]
    code = p.inputs["profit_currency"]
    after = current(request, job, code)
    actual = after["profit"] if after else None
    unchanged_scope = bool(before and after) and before["quote"] == after["quote"]
    return dict(
        currency=code,
        prior=before["profit"] if before else None,
        quoted=before["quoted"] if before else None,
        current=actual,
        change=formatted(Decimal(actual) - Decimal(before["profit"]), code)
        if unchanged_scope
        else None,
        difference=after["difference"] if after else None,
        active=flagged(after) if unchanged_scope else None,
    )
