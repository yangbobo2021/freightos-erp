# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The public View API and the assistant share the same permission checks."""

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped
from ..assistant import ProviderError
from ..dialogue import schema
from ..explore.service import Query
from ..intelligence import compose, field_choice, freight, navigation
from ..interaction import changes, directory, opening
from ..report_read import consistent_read
from . import commands


def contract(request, action, target):
    return commands.form(request, commands.lookup(request, action), target)


def transform(request, view, draft, operations):
    return changes.apply(request, view, draft, operations, contract)


class Destinations(Scoped, APIView):
    @consistent_read
    def get(self, request):
        return Response(directory.places(request))


class Adjust(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request):
        data = request.data
        schema.check_keys(data, ("view", "draft", "operations"))
        return Response(
            transform(request, data.get("view", {}), data.get("draft", {}), data.get("operations"))
        )


def named(request, thread, view, keys):
    """Resolve local labels before the business-reading classifier can claim them."""
    en = request.data.get("lang") == "en"
    result = dict(mode="local", sources=[], offers=[], followups=[])
    if len(keys) != 1:
        answer = (
            "Several views match. Specify the workflow or report."
            if en
            else "找到多个视图，请同时说明所属业务或报表。"
        )
    else:
        key = keys[0]
        try:
            result["interaction"] = transform(
                request, view, thread.draft if thread else {}, [dict(op="open", view=key)]
            )
            title = directory.by_key(request, key).label[en]
            answer = f"Destination: {title}." if en else f"目标页面为「{title}」。"
        except opening.NeedsRecord as exc:
            answer = opening.PREREQUISITES[exc.requirement][en]
    return Response(dict(result, answer=answer))


def interpret(request, thread, view, *, allow_external=True, query_only=False):
    if request.data.get("purpose", "answer") != "answer":
        return
    continuing = request.data.get("context") or (
        thread and thread.memory.get("scope") and request.data.get("work", {}).get("carry", True)
    )
    text = request.data.get("question")
    core, layout = compose.presentation(text)
    if not query_only and (question := freight.named(request, core)):
        return explain(request, question, layout=layout)
    try:
        if operations := compose.plan(request, text, view):
            return explain(request, operations=operations)
    except compose.UnknownField as unknown:
        if not allow_external:
            return
        return clarify(request, unknown, text, view)
    if query_only:
        return
    if question := freight.question(core):
        return explain(request, question, layout=layout)
    ops = navigation.plan(request, text, view, continuing=continuing)
    if not ops:
        return
    if thread and thread.proposal and any(op["op"] == "fill" for op in ops):
        raise ValidationError("已有待确认的预览，请先核对并确认或撤回。")
    result = transform(request, view, thread.draft if thread else {}, ops)
    en = request.data.get("lang") == "en"
    if "form" in result:
        answer = (
            "Draft ready. Review the fields and preview the impact before confirming."
            if en
            else "草稿已准备好。请核对字段，预览影响后再确认执行。"
        )
    elif result["view"].get("evidence"):
        answer = "Review the source records below." if en else "已展开选中记录的凭据和版本。"
    else:
        answer = (
            "Updated the view. You can keep adjusting it here."
            if en
            else "视图已调整，可以在页面上继续修改。"
        )
    return Response(
        dict(mode="local", answer=answer, sources=[], offers=[], followups=[], interaction=result)
    )


def clarify(request, problem, text, view):
    degraded = False
    try:
        proposal = field_choice.suggest(
            request, problem, text, view, lambda ops: transform(request, {}, {}, ops)
        )
    except ProviderError:
        if not request.data["work"].get("fallback"):
            raise
        degraded = True
        proposal = None
    en = request.data.get("lang") == "en"
    if proposal:
        title = proposal["title"]
        answer = (
            f"Does “{problem.phrase}” mean “{title}”? Check the wording before asking again. No query has run."
            if en
            else f"“{problem.phrase}”是指“{title}”吗？请核对措辞后再提问，本次尚未查询。"
        )
    else:
        answer = (
            f"Could not identify “{problem.phrase}”. Choose a field from the view and ask again. No query has run."
            if en
            else f"无法确定“{problem.phrase}”的含义。请从业务视图选择字段，再次提问。本次尚未查询。"
        )
    return Response(
        dict(
            mode="local" if degraded else request.data["mode"],
            degraded=degraded,
            answer=answer,
            suggestion=proposal,
            offers=[],
            sources=[],
            followups=[],
        )
    )


def totals(query, en):
    labels = {
        "sum": ("合计", "Total"),
        "avg": ("平均", "Average"),
        "min": ("最低", "Minimum"),
        "max": ("最高", "Maximum"),
    }
    for name, items in query.result["totals"].items():
        op, _, key = name.partition(":")
        if op not in labels:
            continue
        heading = labels[op][en] + " " + query.root.meta[key]["title"][en]
        for row in items:
            amount = row["value"]
            if amount is None:
                amount = "No basis" if en else "依据不足"
            else:
                amount = str(amount)
                if "." in amount:
                    amount = amount.rstrip("0").rstrip(".")
                if row["unit"]:
                    amount += " " + row["unit"]
            missing = row["missing"]
            if missing:
                amount += f" ({missing} missing)" if en else f"（缺 {missing} 条）"
            yield heading + " · " + amount


@consistent_read
def explain(request, view=None, *, operations=None, layout=""):
    actions = operations or [dict(op="query", value=view)]
    if layout:
        actions.extend(compose.trailing(layout, view["kind"]))
    interaction = transform(request, {}, {}, actions)
    query = Query(request, interaction["view"]).run()
    data = query.result
    c = data["counts"]
    interaction["result"] = {k: data[k] for k in ("counts", "reasons", "digest", "totals", "basis")}
    en = request.data.get("lang") == "en"
    if query.term or operations:
        term = query.term
        title = (
            f"{term.title} · v{term.version} · {term.summary}"
            if term
            else query.root.subject.title.split("|")[en]
        )
        if query.root.at:
            title += " · " + data["basis"]["at"]
        answer = (
            title
            + "\n"
            + (
                f"Of {c['population']} records, {c['matched']} matched, {c['missing']} lack evidence and {c['excluded']} were excluded."
                if en
                else f"已核对全部 {c['population']} 条，命中 {c['matched']} 条，缺少判断依据 {c['missing']} 条，明确不符 {c['excluded']} 条。"
            )
        )
    elif en:
        answer = f"Reviewed {c['population']} shipments. {c['matched']} matched, {c['missing']} lack evidence and {c['excluded']} were excluded. The opening date uses office time. Profit and destination variance use posted net amounts. Cancelled shipments are excluded."
    else:
        answer = f"已核对全部 {c['population']} 票，命中 {c['matched']} 票，缺少判断依据 {c['missing']} 票，明确不符 {c['excluded']} 票。按机构当地建单日计算，排除已取消单票，毛利与目的地超支按已开账未税金额核对。"
    overall = list(totals(query, en))
    for metric in overall[:10]:
        answer += "\n" + metric
    if len(overall) > 10:
        answer += "\nSee the view for all unit totals." if en else "\n各单位的完整汇总见业务视图。"
    sample = [query.pack(r) for r in query.buckets[True][:8]]
    for row in sample[:3]:
        v = row["values"]
        parts = []
        for f, zh, eg in (
            ("margin_pct", "毛利率", "margin"),
            ("destination_overrun_pct", "目的地超支", "destination overrun"),
        ):
            if v.get(f) is not None:
                parts.append(f"{eg if en else zh} {float(v[f]):.3f}".rstrip("0").rstrip(".") + "%")
        if v.get("customer.terms_days") is not None:
            parts.append(
                ("credit days " if en else "客户账期 ")
                + str(v["customer.terms_days"])
                + ("" if en else " 天")
            )
        if v.get("actual_profit") is not None:
            parts.append(
                ("profit " if en else "毛利 ") + v["actual_currency"] + " " + v["actual_profit"]
            )
        if parts:
            answer += "\n" + row["number"] + " · " + " · ".join(parts)
    sources = [
        dict(kind=r["kind"], id=r["id"], number=r["number"], url=r["path"])
        for r in sample
        if r["path"]
    ]
    return Response(
        dict(
            mode="local",
            answer=answer,
            sources=sources,
            offers=[],
            followups=[],
            interaction=interaction,
        )
    )
