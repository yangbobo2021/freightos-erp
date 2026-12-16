# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Schedules are editable hypotheses over live work, not new deadlines or assignments."""

import re
from collections import Counter, defaultdict
from datetime import date, datetime
from urllib.parse import urlencode

from ...agenda.queue import WorkSignature, worklist
from ...agenda.signals import rank
from ...models import Membership
from ...questions.worklist import PREVIEW, evidence
from ...report_read import consistent_read
from ..worklist import TYPES, WINDOWS
from . import calendar, intent
from .context import weekday

FILTERS = ("scope", "window", "from_on", "through", "nature", "priority", "group", "order")


def terms(ctx, q, request):
    text = calendar.words(q.text)
    span = calendar.resolve(text, ctx.today)
    old = (ctx.plan or q.prior.get("agenda", {})) if request.continuing else {}
    choice = request.personal.choice if request.personal else None
    team = request.tool == "get_team_workload"
    plan = {k: old[k] for k in (*FILTERS, "away") if k in old}
    if team:
        plan.pop("scope", None)
        plan["team"] = True
        if span.away or span.clear:
            raise calendar.Unclear()
    else:
        plan["scope"] = "mine"
    # "What should I handle today?" includes overdue work, even when
    # users prefer chronological order or are coming from a dated plan.
    if choice and choice.window == "due" and not request.continuing:
        plan["window"] = "due"
        plan["nature"] = choice.nature
    elif span.start:
        plan.pop("window", None)
        plan.update(span.terms())
    elif choice:
        if re.search(r"不限时限|全部时限|所有时限|all dates|any date", text):
            plan.pop("from_on", None)
            plan.pop("through", None)
        plan["window"] = choice.window
        plan["nature"] = choice.nature
    elif not old and not team and request.tool != "get_exceptions":
        if request.tool == "get_upcoming_deadlines":
            plan["window"] = "future"
        elif re.search(r"逾期|overdue|past due", text):
            plan["window"] = "late"
        elif re.search(r"优先|prioriti|今天|today", text):
            plan["window"] = "due"
    if re.search(r"不限类型|全部类型|all types|both types", text):
        plan.pop("nature", None)
    elif re.search(r"业务提醒|reminders?|\balerts?\b", text) and not re.search(
        r"任务|tasks?", text
    ):
        plan["nature"] = "signal"
    elif re.search(r"跟进任务|分派任务|assigned tasks?|tasks? only|只看任务", text) or (
        re.search(r"任务|tasks?", text)
        and not re.search(r"提醒|工作|优先|跟[进踪]|安排|计划|prioriti|follow|plan|reminder", text)
    ):
        plan["nature"] = "task"
    if request.tool == "get_exceptions" or intent.URGENT.search(text):
        plan["priority"] = "0"
    if span.away:
        plan["away"] = str(span.away)
    if span.clear:
        plan.pop("away", None)
    order = old.get("order", ctx.order)
    if intent.CHRONO.search(text) or (
        request.tool == "get_upcoming_deadlines" and not intent.PRIORITY.search(text)
    ):
        order = "time"
    if intent.PRIORITY.search(text):
        order = "priority"
    plan["order"] = order
    return {k: v for k, v in plan.items() if v}


def filters(plan):
    return {
        key: plan[key]
        for key in FILTERS
        if plan.get(key) and (key != "order" or plan[key] == "time")
    }


def url(params):
    return "/decisions" + ("?" + urlencode(params) if params else "")


def dated(params, day):
    return url(dict(params, from_on=day, through=day))


def grouped(row, away):
    if row["window"] == "late":
        return "late"
    if away and str(row["due"]) == away:
        return "away"
    if row["priority"] == 0:
        return "urgent"
    return row["window"]


def deadline_minute(row):
    # Fixed-offset instants distinguish both occurrences of the same local minute.
    if row["at"]:
        return datetime.fromisoformat(row["at"]).replace(second=0, microsecond=0)


@consistent_read
def collect(req, plan, now):
    params = filters(plan)
    signature = WorkSignature()
    days = defaultdict(Counter)
    blocks = Counter()
    owners = defaultdict(Counter)
    hours = Counter()
    totals = Counter()
    away = plan.get("away")
    conflicts = []

    def observe(row):
        signature.add(row)
        category = grouped(row, away)
        blocks[category] += 1
        due = str(row["due"] or "")
        totals[row["window"]] += 1
        if minute := deadline_minute(row):
            hours[minute] += 1
        if due and due == away:
            totals["affected"] += 1
            # Retain the first matching work in the same order as its linked
            # day, even when the overall preview ends before that day.
            conflicts.append(row)
            conflicts.sort(key=lambda item: rank(item, params))
            del conflicts[6:]
        key = "review" if row["review"] else row["owner"] or "unassigned"
        for group in (days[due], owners[key]):
            group["count"] += 1
            if row["window"] == "late":
                group["late"] += 1
            if row["priority"] == 0:
                group["urgent"] += 1

    feed = worklist(req, params, size=PREVIEW, observe=observe, at=now)
    stamp = signature.stamp(now.date())
    return dict(
        feed=feed,
        stamp=stamp,
        blocks=dict(blocks),
        totals=totals,
        days=days,
        owners=owners,
        overlaps={k: v for k, v in hours.items() if v > 1},
        conflicts=conflicts,
    )


def team_members(q, owners):
    members = Membership.objects.filter(
        workspace=q.ws,
        active=True,
        user__is_active=True,
        pk__in=[k for k in owners if isinstance(k, int)],
    ).select_related("user")
    names = {m.pk: m.user.get_full_name().strip() or m.user.get_username() for m in members}
    names.update(review=q.t("待我复核", "My reviews"), unassigned=q.t("待分配", "Unassigned"))
    return [
        dict(name=names.get(key, q.t("待核对", "Check owner")), **counts)
        for key, counts in sorted(
            owners.items(), key=lambda pair: (-pair[1]["count"], str(pair[0]))
        )
    ]


def dates_label(plan, en):
    window = WINDOWS[plan.get("window", "")][en]
    if plan.get("from_on"):
        start, end = plan["from_on"], plan["through"]
        days = start if start == end else start + (" to " if en else " 至 ") + end
        return days + " · " + window if plan.get("window") else days
    return window


def absence(q, ctx, plan, count):
    if not plan.get("away"):
        return ""
    away = date.fromisoformat(plan["away"])
    label = f"{away} {weekday(away, q.en)}"
    if plan.get("from_on") and not plan["from_on"] <= str(away) <= plan["through"]:
        return q.t(
            f"假设休假日 {label} 在原计划之外，未扩大查询范围。",
            f"The assumed absence on {label} falls outside this plan. The range is unchanged.",
        )
    if not count:
        return q.t(
            f"假设 {label} 请假，本次范围内没有当天到期的事项。",
            f"If you are away on {label}, nothing in this plan is due that day.",
        )
    prior = away - calendar.DAY
    before = (
        q.t(f"最迟在 {prior} 核实能否提前办完", f"By {prior}, check what can be finished early")
        if prior >= ctx.today
        else q.t("请立即核对", "Review now")
    )
    return q.t(
        f"假设 {label} 请假，{count} 项工作当天到期。{before}，其余请确认接手人和交接凭据。",
        f"If you are away on {label}, {count} items are due that day. {before} and confirm a handover for the rest.",
    )


def options(q, plan):
    if plan.get("away"):
        yield q.t("取消请假假设", "Clear absence")
    if plan.get("order") == "time":
        yield q.t("按优先级重排", "Replan by priority")
    else:
        yield q.t("按到期时间重排", "Replan by deadline")
    yield q.t("重新查询", "Refresh")


def source(q, row):
    item = evidence(q, row)
    task = row if row["kind"] == "task" else row.get("task")
    if task and row["mine"]:
        item["task_number"] = task["number"]
        item["task_to"] = f"/tasks/{task['id']}"
    return item


def first_item(q, plan, items, handover):
    if plan.get("team") or not items:
        return None
    first = handover[0] if handover else items[0]
    if handover:
        why = q.t("假设请假日到期，提前核实交接", "Due on the assumed day off. Check cover early.")
    elif first["window"] == "late":
        why = q.t("已逾期，核实当前进度", "Overdue. Check progress.")
    elif first["window"] == "none":
        why = q.t("未设时限，核实截止时间", "No deadline. Confirm the cutoff.")
    elif plan["order"] == "time":
        why = q.t("按时限排序，最早到期", "Earliest deadline in this plan.")
    elif first["priority"] == 0:
        why = q.t("工作台已标为紧急", "Flagged as urgent in the action center.")
    elif first["window"] == "today":
        why = q.t("今天到期，核对剩余时间", "Due today. Check the remaining time.")
    else:
        why = q.t("按工作台优先级和时限排序", "Ranked by action center priority and deadline.")
    return dict(value=first["value"], deadline=first["note"], to=first["to"], reason=why)


def read(ctx, q, plan):
    result = collect(q.req, plan, ctx.now)
    feed = result["feed"]
    stamp = result["stamp"]
    params = filters(plan)

    ctx.work_snapshot = (params, stamp)
    items = []
    for row in feed["results"]:
        item = source(q, row)
        item.update(
            reason=row["why"][q.en],
            bucket=grouped(row, plan.get("away")),
            away=bool(plan.get("away") and str(row["due"]) == plan["away"]),
            overlap=deadline_minute(row) in result["overlaps"],
        )
        items.append(item)
    totals = result["totals"]
    team = bool(plan.get("team"))
    full = feed["count"]
    tasks = feed["types"].get("task", 0)
    start = dates_label(plan, q.en)
    who = q.t("团队", "Team") if team else q.t("我负责的", "My ")
    kind = TYPES[plan.get("nature", "")][q.en]
    title = who + kind + " · " + start
    scope = q.t("团队", "Your team has") if team else q.t("你", "You have")
    summary = (
        q.t(
            f"{start}，{scope}有 {full} 项待处理工作，其中 {tasks} 项跟进任务、{full - tasks} 项业务提醒。",
            f"{start}. {scope} {full} open items, including {tasks} tasks and {full - tasks} reminders.",
        )
        if full
        else q.t(f"{start}，没有符合条件的待处理事项。", f"{start}. No matching open work.")
    )
    away = absence(q, ctx, plan, totals["affected"])
    if away:
        summary += " " + away
    notes = []
    old = q.prior.get("schedule") or {}
    changed = bool(old and filters(old) == params and q.prior.get("digest") != stamp)
    if changed:
        notes.append(
            q.t(
                "工作或机构日期已变化，已按当前记录重算。",
                "Work or the office date changed. Results are current.",
            )
        )
    if full > len(items):
        notes.append(
            q.t(
                f"列出前 {len(items)} 项，统计包含全部 {full} 项。",
                f"Showing {len(items)} of {full}. Counts include all matches.",
            )
        )
    if plan.get("from_on"):
        notes.append(
            q.t(
                "按机构自然日和到期日统计，含首尾两天，不含区间外逾期和无时限事项。",
                "Inclusive office dates. Earlier overdue work and undated items are outside this range.",
            )
        )
    if plan.get("away"):
        notes.append(
            q.t(
                "仅为假设，未登记请假、调整期限或转交任务。排班和接手人可用性待核实。",
                "A scenario only. No leave, reassignment or deadline change. Verify shifts and availability.",
            )
        )
    if plan.get("priority") == "0":
        notes.append(
            q.t("只看工作台标记为紧急的事项。", "Only urgent action center items are included.")
        )
    if ctx.screen["selection"]:
        notes.append(
            q.t("工作清单不限于当前选择的记录。", "This list extends beyond the current selection.")
        )
    # An empty calendar date is useful in a short plan. Never turn an
    # empty date into evidence that a person is free or the office is open.
    if plan.get("from_on"):
        start_date = date.fromisoformat(plan["from_on"])
        length = (date.fromisoformat(plan["through"]) - start_date).days + 1
        if length <= 14:
            for offset in range(length):
                result["days"][str(start_date + calendar.DAY * offset)].setdefault("count", 0)
    days = [
        dict(
            date=key,
            weekday=weekday(date.fromisoformat(key), q.en) if key else "",
            to=dated(params, key) if key else url(dict(params, window="none")),
            **counts,
        )
        for key, counts in sorted(result["days"].items(), key=lambda p: p[0] or "9999-12-31")
    ]
    collisions = [
        dict(time=k.isoformat(timespec="minutes"), count=v, to=dated(params, str(k.date())))
        for k, v in sorted(result["overlaps"].items())
    ]
    forecast = dict(
        order=plan["order"],
        team=team,
        days=days,
        blocks=result["blocks"],
        overlaps=collisions,
        away=plan.get("away", ""),
        affected=totals["affected"],
        handover=[source(q, r) for r in result["conflicts"]],
        owners=team_members(q, result["owners"]) if team else [],
    )
    if totals["affected"]:
        forecast["affected_to"] = dated(params, plan["away"])
    if first := first_item(q, plan, items, forecast["handover"]):
        forecast["first"] = first
    answer = "\n".join(
        [
            summary,
            *(
                [q.t("先核对 ", "Check first ") + first["value"] + " · " + first["reason"]]
                if first
                else []
            ),
            *(" · ".join(x for x in (r["note"], r["label"], r["value"]) if x) for r in items),
        ]
    )
    reply = q.result(
        answer,
        title,
        scope=dict(schedule=plan, digest=stamp),
        to=url(params),
        notes=notes,
        changed=changed,
        rows=items,
        options=options(q, plan),
        agenda=dict(
            summary=summary,
            filters=params,
            date=str(ctx.today),
            total=full,
            tasks=tasks,
            reminders=full - tasks,
            late=totals["late"],
            today=totals["today"],
        ),
        schedule=forecast,
    )
    reply["proof"]["as_of"] = feed["as_of"]
    return reply
