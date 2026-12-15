# SPDX-FileCopyrightText: 2026 yangbobo2021
"""The public View API and the assistant share the same permission checks."""

from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Scoped
from ..dialogue import schema
from ..intelligence import navigation
from ..interaction import changes
from ..report_read import consistent_read
from . import commands


def contract(request, action, target):
    return commands.form(request, commands.lookup(request, action), target)


def transform(request, view, draft, operations):
    return changes.apply(request, view, draft, operations, contract)


class Adjust(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request):
        data = request.data
        schema.check_keys(data, ("view", "draft", "operations"))
        return Response(
            transform(request, data.get("view", {}), data.get("draft", {}), data.get("operations"))
        )


def interpret(request, thread, view):
    if request.data.get("purpose", "answer") != "answer":
        return
    continuing = request.data.get("context") or (
        thread and thread.memory.get("scope") and request.data.get("work", {}).get("carry", True)
    )
    ops = navigation.plan(request, request.data.get("question"), view, continuing=continuing)
    if not ops:
        return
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
