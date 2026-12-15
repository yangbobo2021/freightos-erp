# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Identity, date and workflow facts are local even when a model requests the tool."""

from ...dialogue.references import freeze
from ...semantics.catalogue import SUBJECTS
from .calendar import Unclear, resolve
from .context import actor, weekday


def day_text(day, en):
    return (
        f"{day.isoformat()} ({weekday(day, en)})"
        if en
        else f"{day.year}年{day.month}月{day.day}日，{weekday(day, en)}"
    )


def calendar(ctx, q):
    try:
        dates = resolve(q.text, ctx.today)
    except Unclear:
        return clarify(q)
    start, end = dates.start or ctx.today, dates.end or ctx.today
    day = day_text(start, q.en)
    now = ctx.now.strftime("%H:%M")
    zone = ctx.req.workspace.time_zone
    if start != end:
        answer = q.t(
            f"{day}至{day_text(end, False)}，共 {(end - start).days + 1} 个自然日。",
            f"{day} to {day_text(end, True)}, {(end - start).days + 1} calendar days.",
        )
    elif start == ctx.today:
        answer = q.t(f"今天是{day}。", f"Today is {day}.")
    else:
        answer = q.t(f"{day}。", f"{day}.")
    answer += q.t(f"机构当地时间为 {now}（{zone}）。", f" Office time is {now} ({zone}).")
    return q.result(
        answer,
        q.t("机构日历", "Office calendar"),
        options=[
            q.t("今天我该跟进什么？", "What should I follow up on today?"),
            q.t("安排我未来三天的工作", "Plan my work for the next three days"),
        ],
        calendar=dict(start=str(start), end=str(end), weekday=weekday(start, q.en)),
    )


def identity(ctx, q):
    person = actor(ctx.req)
    name, office, role = person["name"], person["office"], ctx.role_title()
    return q.result(
        q.t(
            f"你是 {name}，当前在「{office}」以{role}身份工作。",
            f"You are {name}, working as {role} in {office}.",
        ),
        q.t("当前登录身份", "Signed-in profile"),
        options=[q.t("我可以做什么？", "What can I do?"), q.t("我的待办", "My open items")],
    )


def work_context(ctx, q):
    screen = ctx.screen
    topic = SUBJECTS.get(screen["subject"])
    label = topic.title.split("|")[q.en] if topic else q.t("工作台", "Workspace")
    count, step, steps = screen["selection"], screen["step"], screen["steps"]
    rows = []
    for item in freeze(q.req, ctx.view.get("selected", [])[:12] if ctx.carry else []):
        kind, facts = item["kind"], item["facts"]
        if topic := SUBJECTS.get(kind):
            rows.append(
                dict(
                    label=topic.title.split("|")[q.en],
                    value=str(facts.get("number") or facts.get("name") or item["target"]),
                    note=q.t("版本 ", "Version ") + str(item["observed"]),
                    to=topic.path(dict(facts, id=item["target"])),
                )
            )
    answer = q.t(
        f"当前在{label}，已选 {count} 条记录，设置了 {screen['filters']} 项筛选。",
        f"Current view is {label}, with {count} selected and {screen['filters']} filters.",
    )
    if steps:
        answer += q.t(f"已完成 {step}/{steps} 步。", f" {step}/{steps} steps completed.")
    if screen["draft"]:
        answer += q.t("对话中有一份待核对的草稿。", " The conversation has a draft for review.")
    return q.result(answer, q.t("当前工作", "Current work"), rows=rows)


def clarify(q):
    return q.result(
        q.t(
            "请指定明确的自然日或连续日期范围（最多 90 天）。尚未核实机构节假日或排班，不能推断工作日。",
            "Specify a calendar date or a range of up to 90 days. Office holidays and shifts are unverified.",
        ),
        q.t("核对日期", "Check dates"),
        scope=q.prior or None,
    )
