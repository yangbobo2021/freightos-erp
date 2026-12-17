# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Prove who must advance the work, within an independently verified object scope."""

from ...application.history import permitted
from ...foundation.roles import DESK, SALES, STAFF, Role
from ...ownership.catalog import catalogue, stage_title, title
from ...ownership.read import Book, visible
from ...report_read import consistent_read
from ...rfq.query import browse
from ...semantics.rfq import STAGES
from . import calendar, enquiries, evidence, knowledge

TOOL = "get_work_responsibility"
DESCRIPTION = (
    "实时查证谁负责、哪个岗位推进、交给谁、谁分派和期限。"
    "Current responsible people, roles, dispatcher, handovers and due times. "
    "Use for accountability, even without selection on the enquiry list. "
    "The ERP resolves the current view, stated stage, selected records or full reference locally."
)
FIELDS = [
    "Current accountable person and role per record, capacity (dispatch, handle or review).",
    "Deadline, handover recipient when visible, and routing or follow-up action.",
    "Scope, stage, count and link to authorized evidence. No reassignment.",
]
PREFIXES = {
    "E": "inbox",
    "T": "tasks",
    "S": "shipments",
    "Q": "quotes",
    "M": "consols",
    "D": "documents",
}
LIMIT = 10


def holder(q, info):
    name = info["name"]
    role = Role(info["role"])
    job = q.t(str(role.label), role.value.capitalize())
    identity = q.t(f"{name}（{job}）", f"{name} ({job})")
    if info["capacity"] == "dispatch":
        text = q.t(f"由{identity}负责分派", f"{identity} is responsible for dispatch")
        if info["reason"] == "review_gap":
            text += q.t("，需要另选有权复核的人员", " and must find an independent reviewer")
    elif info["capacity"] == "review":
        text = q.t(f"由{identity}负责复核", f"{identity} is responsible for review")
    else:
        text = q.t(f"由{identity}负责经办", f"{identity} is the handler")
    when = ""
    if offer := info["pending"]:
        when = enquiries.clock(offer["respond_by"])
        text += q.t(
            f"。待{offer['name']}接手，回复期限为 {when}。接手前责任不变",
            f". Awaiting acceptance by {offer['name']} by {when}. Ownership stays unchanged until acceptance",
        )
    dispatch, due = enquiries.clock(info["dispatch_by"]), enquiries.clock(info["due"])
    if dispatch:
        text += q.t("。分派期限 ", ". Assign by ") + dispatch
    if due and due not in (when, dispatch):
        text += q.t("。最早跟进期限 ", ". Next action due ") + due
    if info["late"]:
        text += q.t("（已超时）", " (overdue)")
    return text


def enquiry_entry(q, row):
    stage = STAGES[row["stage"]].split("|")[q.en]
    info = row.get("responsibility")
    to = f"/rfqs/{row['id']}"
    note = holder(q, info) if info else q.t("已结束，无在办责任。", "Closed. No active obligation.")
    if info:
        if info["capacity"] == "dispatch" and not info["pending"]:
            note += q.t(
                "。由销售或定价同事接手，有相应权限的主管或管理员也可经办",
                ". A sales or pricing colleague, or an authorized manager or administrator, can take it",
            )
        if not info["pending"]:
            note += q.t("。", ". ") + row["next_step"][q.en]
        if row["stage"] in ("source", "buying") and q.req.member.role in SALES:
            to += "#suppliers"
    return dict(
        target=row["id"],
        version=row["version"],
        label=row["number"],
        stage=row["stage"],
        value=stage,
        note=note,
        to=to,
        info=info,
    )


def record_entries(ctx, q, now, kind, *, targets=None, codes=None):
    source = permitted(q.req, kind)
    key = source.resource
    if key not in catalogue():
        raise calendar.Unclear()
    if targets is not None:
        wanted = targets
        qs = source.qs.filter(pk__in=targets)
    else:
        wanted = codes
        qs = source.qs.filter(number__in=codes)
    ids = list(qs.order_by("pk").values_list("pk", flat=True).distinct()[:101])
    if not ids or len(ids) != len(set(wanted)) or len(ids) > 100:
        raise calendar.Unclear()
    if key == "enquiry":
        from ...rfq.progress import project, records

        return [
            enquiry_entry(q, projected)
            for projected in current_enquiries(
                q, now, records(q.ws).filter(pk__in=ids).order_by("pk"), project
            )
        ]
    book = Book(q.ws, now, resources=[key], targets=ids)
    rows = []
    for pk in ids:
        span = book.held.get((key, pk))
        if not span or not visible(q.ws, q.req.member.role, span):
            raise calendar.Unclear()
        info = book.describe(span)
        if not book.permitted(q.req, span):
            info = dict(info, to="", pending=None, escalation=None)
        rows.append(work_entry(q, span, info))
    return rows


def current_enquiries(q, now, rows, project):
    book = Book(q.ws, now, resources=["enquiry"], targets=[m.pk for m in rows])
    for item in rows:
        row = project(item, now, role=q.req.member.role)
        book.enquiry(row, q.req.member)
        yield row


def work_entry(q, span, info):
    return dict(
        target=span.target,
        version=span.source_version,
        label=span.number,
        value=title(span.resource)[q.en] + " · " + stage_title(span.resource, span.stage)[q.en],
        note=holder(q, info),
        to=info["to"] or span.path,
        info=info,
    )


def stages_in(text):
    # The same business vocabulary used by the desk binds data conditions.
    return knowledge.rfq_stages(knowledge.matches(calendar.words(text), screen="rfq"))


def source_text(tool, question, source):
    if tool == knowledge.ENQUIRIES:
        return question
    if tool in (TOOL, "get_enquiry_status") and not evidence.NUMBER.search(source):
        # A follow-up can refer to a stage or reference in the previous passage.
        # An explicitly numbered subquestion keeps its own independent target.
        return question
    return source


def selection(ctx, q, text):
    refs = {(prefix + digits).upper() for prefix, digits in evidence.NUMBER.findall(text)}
    if refs:
        kinds = {PREFIXES.get(prefix.upper()) for prefix, _ in evidence.NUMBER.findall(text)}
        if len(kinds) != 1 or None in kinds:
            raise calendar.Unclear()
        return kinds.pop(), dict(codes=sorted(refs))
    if not ctx.carry:
        raise calendar.Unclear()
    selected = ctx.view.get("selected", [])
    if selected:
        if len({x["kind"] for x in selected}) != 1:
            raise calendar.Unclear()
        return selected[0]["kind"], dict(targets=[x["id"] for x in selected])
    route = ctx.view.get("route", "").rstrip("/")
    if route.startswith("/responsibilities/"):
        fields = route.split("/")
        if len(fields) != 4 or not fields[3].isdecimal() or not 0 < int(fields[3]) < 2**63:
            raise calendar.Unclear()
        return "duty", dict(resource=fields[2], target=int(fields[3]))
    if route == "/rfqs" and ctx.view.get("kind") == "inbox":
        return "desk", {}
    if prior := q.prior.get("rfq", {}).get("id"):
        return "inbox", dict(targets=[prior])
    raise calendar.Unclear()


def desk(ctx, q, now, stages):
    if q.req.member.role not in DESK:
        raise calendar.Unclear()
    view = ctx.view
    params = dict(view.get("filters", {}))
    params.pop("focus", None)
    if any(not isinstance(value, str) for value in params.values()):
        raise calendar.Unclear()
    result = browse(q.req, params, now=now)
    current = {row["id"]: row for row in result["results"]}
    supplied = view.get("visible", [])
    if any(
        r["kind"] != "inbox"
        or r["id"] not in current
        or r.get("version") not in (None, current[r["id"]]["version"])
        for r in supplied
    ):
        raise calendar.Unclear()
    # Only a page proven against the current authorized query can be a scope.
    # Without client row references the same authorized page is read on the server.
    ids = [r["id"] for r in supplied] if "visible" in view else list(current)
    if len(ids) != len(set(ids)):
        raise calendar.Unclear()
    rows = [
        enquiry_entry(q, current[k]) for k in ids if not stages or current[k]["stage"] in stages
    ]
    link = enquiries.path(params)
    return dict(
        kind="desk",
        rows=rows,
        visible=len(ids),
        all=result["count"],
        to=link,
        page=result["page"],
        stages=list(stages),
        scope=params,
    )


def read(ctx, q, text):
    if q.req.member.role not in STAFF:
        raise calendar.Unclear()
    kind, binding = selection(ctx, q, text)
    stages = stages_in(text) if kind in ("desk", "inbox") else ()
    if len(stages) > 1:
        raise calendar.Unclear()

    @consistent_read
    def load(now):
        if kind == "desk":
            return desk(ctx, q, now, stages)
        if kind == "duty":
            book = Book(q.ws, now)
            span = book.get(q.req, **binding)
            if span.until:
                raise calendar.Unclear()
            rows = [work_entry(q, span, book.describe(span))]
        else:
            rows = record_entries(ctx, q, now, kind, **binding)
        if stages and any(r["stage"] not in stages for r in rows):
            raise calendar.Unclear()
        return dict(kind=kind, rows=rows)

    result = enquiries.freeze(ctx, load)
    rows = result["rows"]
    count = len(rows)
    lines = []
    if kind == "desk":
        size = result["visible"]
        stage = STAGES[stages[0]].split("|")[q.en] if stages else ""
        lines.append(
            q.t(
                f"当前页核实了 {size} 份询价，"
                + (f"其中「{stage}」有 {count} 份。" if stage else "以下按当前记录列出。"),
                f"Checked {size} enquiries on this page. "
                + (f"{count} at {stage}." if stage else "Current records below."),
            )
        )
        if size < result["all"]:
            lines.append(
                q.t(
                    f"筛选结果共 {result['all']} 份，本次只核对当前页可见记录。",
                    f"Only visible records on this page were checked out of {result['all']} matches.",
                )
            )
    if not count:
        lines.append(
            q.t(
                "当前范围没有匹配的询价，请核对筛选条件或选择记录。",
                "No matching enquiries in this scope. Check the filters or select a record.",
            )
        )
    elif count > 1:
        lines.append(
            q.t(
                f"涉及 {count} 项工作，逐项列出负责人。",
                f"{count} items. Ownership is shown per item.",
            )
        )
    shown = rows[:LIMIT]
    lines.extend(f"{r['label']} · {r['value']} · {r['note']}" for r in shown)
    if count > LIMIT:
        lines.append(q.t(f"这里只列出前 {LIMIT} 项。", f"Showing the first {LIMIT} items."))
    if shown and any(r["info"] and r["info"]["due"] for r in shown):
        lines.append(q.t("机构时区 ", "Office time zone ") + q.ws.time_zone)
    refs = [{k: r[k] for k in ("label", "value", "note", "to")} for r in shown]
    to = rows[0]["to"] if count == 1 else result.get("to", "")
    if count == 1 and (info := rows[0]["info"]) and info["to"] and info["to"] != to:
        refs.append(
            dict(
                label=q.t("核对分派与交接", "Check handover"),
                value=rows[0]["label"],
                to=info["to"],
                note="",
            )
        )
    proof = dict(
        scope=kind,
        count=count,
        visible=result.get("visible"),
        stage=stages[0] if stages else "",
        holders=[
            dict(
                number=r["label"],
                member=r["info"]["member"],
                capacity=r["info"]["capacity"],
                span=r["info"]["id"],
            )
            for r in shown
            if r["info"]
        ],
    )
    continuation = None
    if kind in ("inbox", "desk") and count == 1:
        continuation = {"rfq": {"id": rows[0]["target"]}}
    return q.result(
        "\n".join(lines),
        q.t("当前责任与交接", "Current ownership"),
        scope=continuation,
        to=to,
        rows=refs,
        ownership=proof,
    )
