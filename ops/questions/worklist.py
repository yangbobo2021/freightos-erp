# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Answer with a bounded preview and totals from the same complete, authorized queue."""

from urllib.parse import urlencode

from django.conf import settings

from ..agenda.queue import WorkSignature, worklist
from ..agenda.signals import nature
from ..intelligence import guide
from ..intelligence.worklist import READS, TYPES, WINDOWS, interpret
from ..report_read import consistent_read

PREVIEW = 12
CLARIFY = {
    "owner": (
        "这份清单只查你负责的工作。要查看本人待办，还是打开工作概览看团队情况？",
        "This list is for your own work. Show your items or the workspace overview?",
    ),
    "time": (
        "这份待办清单无法按指定日期筛选。可以查已逾期、今天到期、以后到期或全部时限。",
        "That date filter is unavailable. Choose overdue, due today, upcoming or all dates.",
    ),
    "filter": (
        "这项要求超出了个人待办查询范围。可以按时限和类型查你负责的未完成工作。本次未变更任何记录。",
        "I can check your open items by deadline and type. No records were changed.",
    ),
}


def answer(q, text, remote):
    tracking = bool(
        q.prior.get("transport") or q.prior.get("matches") or q.req.data.get("shipment")
    )
    intent = interpret(text, q.prior.get("agenda"), tracking=tracking)
    if not intent:
        return
    q.text = text
    choice = intent.choice
    mode = "local"
    if remote and not intent.clarify and not intent.followup:
        if ctx := getattr(q.req, "assistant_context", None):
            from ..intelligence.agent.runtime import run

            return run(ctx, q, remote=True)
        # Never send previous turns, materialized work, an identity or a selected job.
        proposal = guide.consult(q, {}, personal=intent)
        mode = settings.AI_PROVIDER
        if proposal["kind"] == "agenda":
            choice = READS[proposal["options"][0]]
    if not choice:
        choices = (
            [q.t("工作概览", "Workspace overview")]
            if intent.clarify == "owner"
            else [
                q.t("我的逾期待办", "My overdue items"),
                q.t("我今天到期的待办", "My items due today"),
            ]
        )
        return q.result(
            q.t(*CLARIFY[intent.clarify or "filter"]),
            q.t("确认个人待办范围", "Choose your worklist"),
            scope=q.prior if intent.followup else None,
            options=[q.t("我的全部待办", "All my open items"), *choices],
            mode=mode,
        )
    return read(q, choice, mode=mode)


def evidence(q, row):
    number = row["number"]
    title = row.get("title") or row["label"][q.en]
    if task := row.get("task"):
        number += " · " + task["number"]
        title += " · " + task["title"]
    elif row["kind"] != "task" and row.get("customer"):
        title += " · " + row["customer"]
    due = row["at"][:16].replace("T", " ") if row["at"] else str(row["due"] or "")
    if offset := row.get("utc_offset"):
        due += " UTC" + offset
    time = WINDOWS[row["window"]][q.en].removesuffix(" only")
    return dict(
        number=row["number"],
        label=number,
        value=title,
        note=due,
        window=row["window"],
        priority=row["priority"],
        nature=nature(row),
        deadline=time,
        to=row["path"],
        step=row["step"][q.en],
    )


def refinements(q, choice):
    if choice.window != "late":
        yield q.t("只看已逾期的", "Overdue only")
    if choice.window != "today":
        yield q.t("只看今天到期的", "Due today only")
    if choice.nature:
        yield q.t("不限类型", "All types")
    else:
        yield q.t("只看跟进任务", "Tasks only")
        yield q.t("只看业务提醒", "Reminders only")
    if choice.window:
        yield q.t("全部时限", "All dates")
    yield q.t("重新查询", "Refresh")


@consistent_read
def read(q, choice, *, mode):
    # Membership and office are bound by Scoped on this request. Neither the
    # classifier nor the signed follow-up scope can supply a different owner.
    terms = dict(scope="mine")
    if choice.window:
        terms["window"] = choice.window
    if choice.nature:
        terms["nature"] = choice.nature
    signature = WorkSignature()
    feed = worklist(q.req, terms, size=PREVIEW, observe=signature.add)
    date = feed["as_of"][:10]
    stamp = signature.stamp(date)
    if ctx := getattr(q.req, "assistant_context", None):
        ctx.work_snapshot = (terms, stamp)
    changed = bool(q.prior.get("agenda") == terms and q.prior.get("digest") != stamp)
    items = [evidence(q, r) for r in feed["results"]]
    total = feed["count"]
    tasks = feed["types"].get("task", 0)
    signals = total - tasks
    late = feed["windows"].get("late", 0) if choice.window in ("", "late", "due") else 0
    today = feed["windows"].get("today", 0) if choice.window in ("", "today", "due") else 0
    kind = TYPES[choice.nature][q.en]
    period = WINDOWS[choice.window][q.en]
    title = q.t("我负责的", "My ") + kind + " · " + period
    if not total:
        summary = q.t(
            f"截至 {date}，你没有符合条件的{kind}（{period}）。",
            f"As of {date}, you have no matching items ({kind}, {period}).",
        )
    else:
        scope = {
            "due": f"今天你有 {total} 项{kind}需要跟进",
            "": f"你负责的未完成{kind}共 {total} 项",
        }.get(choice.window, f"你有 {total} 项{kind}{period}")
        summary = q.t(
            scope, f"You have {total} open {'item' if total == 1 else 'items'} ({kind}, {period})"
        )
        if choice.window in ("due", ""):
            summary += q.t(
                f"，{late} 项已逾期，{today} 项今天到期", f", {late} overdue and {today} due today"
            )
        summary += q.t("。", ".")
        if tasks and signals:
            summary += q.t(
                f"其中有 {tasks} 项跟进任务和 {signals} 项业务提醒。",
                f" {tasks} {'task' if tasks == 1 else 'tasks'} and {signals} {'reminder' if signals == 1 else 'reminders'}.",
            )
        elif not choice.nature:
            summary += q.t(
                "全部是跟进任务。" if tasks else "全部是业务提醒。",
                " All are tasks." if tasks else " All are reminders.",
            )
        if total > len(items):
            summary += q.t(f"下方列出前 {len(items)} 项。", f" Showing the first {len(items)}.")
    notes = []
    if changed:
        notes.append(
            q.t(
                "待办或业务日期已变化，已按当前记录重新查询。",
                "The worklist or business date changed. These are current results.",
            )
        )
    if q.req.data.get("shipment") or q.prior.get("job"):
        notes.append(
            q.t(
                "按本机构内你负责的事项查询，范围不限于所选单票。",
                "This covers your work across the office, beyond the selected shipment.",
            )
        )
    lines = [summary, f"{date} · {title}"]
    for item in items:
        lines.append(
            " · ".join(
                x for x in (item["deadline"], item["label"], item["value"], item["note"]) if x
            )
        )
    return q.result(
        "\n".join(lines),
        title,
        mode=mode,
        scope=dict(agenda=terms, digest=stamp),
        to="/decisions?" + urlencode(terms),
        notes=notes,
        changed=changed,
        rows=items,
        options=refinements(q, choice),
        agenda=dict(
            summary=summary,
            filters=terms,
            date=date,
            total=total,
            tasks=tasks,
            reminders=signals,
            late=late,
            today=today,
        ),
    )
