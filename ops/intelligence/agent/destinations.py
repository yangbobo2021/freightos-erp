# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Direct structured navigation. Account for scope before applying any browser movement."""

import re
from urllib.parse import urlencode

from django.http import Http404
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from ...interaction.opening import PREREQUISITES, NeedsRecord
from ...interaction.routes import pair
from .. import navigation, targets
from . import knowledge

TOOL = "open_view"
PREFIX = "view."
MESSAGES = {
    "choice": (
        "有多个可能的入口，请指定一个页面，或同时给出报表名与指标名。",
        "Several destinations could apply. Name one page or both the report and measure.",
    ),
    "unknown": (
        "没有核实到当前岗位可访问的目标页面，请核对页面名称或访问权限。",
        "No authorised destination was established. Check the page name or access.",
    ),
    "mismatch": (
        "建议的页面与指定目标不一致，已保留当前页面。请核对目标页面。",
        "The suggested destination did not match the request. The current page is unchanged.",
    ),
    "conditions": (
        "无法确认目标页面能保留全部条件，已停留在当前页面。请单独指定入口或筛选条件。",
        "The full scope could not be carried over. Specify the page or the filters separately.",
    ),
}

# Reject machine addresses, operations, negation and unbound restrictions. This
# guard never picks a view. Product terminology is owned by the directory.
LIMITS = re.compile(
    r"[/\\#?=&:：<>\d%％，,;；、]|不要|别打开|仅限|只看|筛选|分组|排序|最近|今天|今日|本周|本月|"
    r"上周|昨天|明天|今年|上月|逾期|超过|低于|大于|小于|或者|还是|以及|同时|但|只要|仅看|除外|并且|并将|"
    r"\b(?:not|without|except|unless|or|and|only|today|this week|last|filter|sort|group|from|where|for|with|in|by)\b",
    re.I,
)


def name(view, en):
    label = view.label[en]
    return pair(view.context)[en] + " · " + label if view.key.startswith("metric.") else label


def blocked(row, q, reason):
    row.update(status="pending", reason="view_" + reason, note=q.t(*MESSAGES[reason]), text="")
    return row


def decide(index, goal, row):
    """Return a public key or a reason. Unrecognised provider text never becomes a URL."""
    refs = goal["keys"]
    if len(refs) != 1:
        return "", "choice" if refs else "unknown"
    ref = refs[0]
    proposed = ref.removeprefix(PREFIX) if ref.startswith(PREFIX) else ""
    if proposed in index.views:
        row["proposed_view"] = proposed
    if len(row["parts"]) != 1 or row["limits"]:
        return "", "conditions"
    # The model, not a list of command prefixes, recognises a request to
    # navigate. When its phrasing is unfamiliar require independent support
    # for the chosen target in the cited passage and reject questions/negation.
    direct = targets.target(row["subject"])
    phrase = direct or row["subject"].strip()
    if not direct and (
        LIMITS.search(phrase)
        or knowledge.QUESTION_FORM.search(phrase.lower())
        or re.search(r"？|不|别|禁止|勿|哪里|如何|几条|多少|don't|never|cannot", phrase, re.I)
    ):
        return "", "conditions"
    matches = index.matches(phrase)
    if len(matches) > 1:
        row["candidates"] = sorted(matches)[:8]
        return "", "choice"
    if proposed not in index.views:
        return "", "unknown"
    if matches:
        if proposed not in matches:
            return "", "mismatch"
        row["binding"] = "label"
        return proposed, ""
    # A provider can select the right list yet omit requested freight dimensions.
    # Bind enum values to the original words and require the existing authorised
    # query engine to account for the same object and all of those dimensions.
    fields, rest = navigation.modifiers(targets.SUFFIX.sub("", phrase))
    if fields:
        item = index.views[proposed]
        if not item.kind or not rest or index.matches(rest) != {proposed}:
            return "", "conditions"
        row.update(binding="filtered", filters=fields)
        return proposed, ""
    # The server owns the cited passage. A second, model-generated transcription
    # could be missing, translated or omit a restriction. It is never evidence.
    # Validate the full source even when the model only returns a public key.
    row["evidence"] = "passage"
    if LIMITS.search(phrase):
        return "", "conditions"
    full = targets.normalize(targets.SUFFIX.sub("", phrase))
    if not full:
        return "", "conditions"
    # Longer registered names take precedence over labels embedded inside
    # them. A second, disjoint destination must remain a separate goal.
    labels = {
        label: keys for label, keys in index.names.items() if len(label) >= 3 and label in full
    }
    if not direct and not labels:
        return "", "conditions"
    for label, keys in labels.items():
        if any(label != other and label in other for other in labels):
            continue
        if proposed not in keys:
            return "", "mismatch"
        choices = index.matches(label)
        if len(choices) > 1:
            row["candidates"] = sorted(choices)[:8]
            return "", "choice"
        # A qualifier attached to a known page needs a typed filter, not a
        # broader opening of that page. A registered, scoped variant matched above.
        if full.endswith("的" + label) or full.startswith(label + "中"):
            return "", "conditions"
    row["binding"] = "semantic"
    return proposed, ""


def present(ctx, q, row, key, results):
    page = ctx.view_index.views[key]
    if len(results) >= 6:
        return blocked(row, q, "choice")
    try:
        change = ctx.navigate(key)
    except NeedsRecord as error:
        row.update(
            status="pending",
            reason="view_selection",
            requires=error.requirement,
            note=q.t(*PREREQUISITES[error.requirement]),
        )
        return row
    except (NotFound, PermissionDenied, Http404, ValidationError):
        return blocked(row, q, "unknown")
    title = name(page, q.en)
    view = change["view"]
    to = view["route"] if page.requires else page.url
    if view.get("filters"):
        to = view["route"] + "?" + urlencode(view["filters"])
    answer = q.t(f"目标页面为「{title}」。", f"Destination: {title}.")
    result = q.result(answer, title, to=to, destination=key)
    result["interaction"] = change
    row["navigation"] = view
    row["reads"].append(dict(tool=TOOL, text=answer, title=title, to=to, index=len(results)))
    results.append(result)
    return row


def planned(ctx, q, row, goal, results):
    key, reason = decide(ctx.view_index, goal, row)
    if reason:
        choices = []
        for candidate in row.pop("candidates", []):
            item = ctx.view_index.views[candidate]
            if not item.requires:
                choices.append(
                    dict(
                        title=pair(item.category)[q.en] + " · " + name(item, q.en),
                        view=ctx.navigate(candidate)["view"],
                    )
                )
        if choices:
            row["destinations"] = choices
        return blocked(row, q, reason)
    if row["binding"] == "filtered":
        if len(results) >= 6 or any(r.get("interaction") for r in results):
            return blocked(row, q, "choice")
        try:
            result = ctx.adjust(row["subject"], False)
        except (ValidationError, PermissionDenied, NotFound, Http404):
            return blocked(row, q, "conditions")
        interaction = (result or {}).get("interaction") or {}
        view = interaction.get("view") or {}
        if (
            interaction.get("level") != 1
            or view.get("route") != "/explore"
            or view.get("kind") != ctx.view_index.views[key].kind
            or view.get("filters") != row["filters"]
        ):
            return blocked(row, q, "conditions")
        row["reads"].append(
            dict(tool="adjust_view", text=result["answer"], title="", to="", index=len(results))
        )
        results.append(result)
        return row
    return present(ctx, q, row, key, results)


def movement(reply, rows):
    # Only one complete, non-conflicting request can move the screen. Multiple
    # verified destinations are independent links, not "last operation wins".
    opened = sum(bool(row.get("navigation")) for row in rows)
    adjusted = sum(r["tool"] == "adjust_view" for row in rows for r in row.get("reads", ()))
    if opened or adjusted:
        if opened + adjusted > 1 or any(row.get("status") == "pending" for row in rows):
            reply.pop("interaction", None)
    return reply
