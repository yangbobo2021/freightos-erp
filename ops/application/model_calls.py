# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Minimal dispatch receipts. Never hold a database lock across the provider call."""

from contextlib import contextmanager

from django.conf import settings
from django.db import transaction
from rest_framework.exceptions import PermissionDenied

from ..access import Conflict, record_event
from ..continuity.gate import serving
from ..foundation import providers
from ..models import Audit, Workspace
from ..quality.usage import observe
from .review import finish

PURPOSES = {
    "assistant_review": "工具依据复核|Tool evidence review",
    "assistant_tools": "对话与工具选择|Conversation and tool selection",
    "work_priority": "工作安排建议|Planning advice",
    "dialogue": "对话与办理指引|Conversation and guidance",
    "instruction": "委托解析|Instruction extraction",
    "document": "单证提取|Document extraction",
    "inbox": "来件提取|Enquiry extraction",
    "receipt": "辅助读取回单|Receipt reading",
    "supplier": "供应商凭据提取|Supplier document extraction",
    "followup": "起草内部任务|Internal task draft",
    "metric": "识别报表问题|Report selection",
    "field": "辨认查询字段|View field matching",
    "answer": "业务问答|Business question",
}
SCOPES = {
    "tool_results": "本次问题、产品操作说明、工具可用状态和比选结论类别|Question, procedures, tool availability and comparison category",
    "context": "本次问题、机构时钟、岗位、视图类别、计划条件与可用工具|Question, office clock, role, view type, planning conditions and available tools",
    "context_counts": "问答上下文及本人工作分类计数|Conversation context and personal work counts",
    "plan_counts": "计划分类计数与可选建议|Planning counts and available recommendations",
    "guidance": "本次问题和可用功能选项|Current question and available features",
    "pasted": "本次粘贴的文字|Pasted text",
    "inbox": "委托主题和正文|Enquiry subject and body",
    "fragment": "选定的回单片段|Selected receipt fragment",
    "image": "单份图片和提取文字|One image and extracted text",
    "text": "单份文件文字|One document text",
    "task": "所选任务标题和说明|Selected task wording",
    "question": "问题和允许的报表选项|Question and allowed report options",
    "fields": "字段短语和获准字段选项|Field phrase and authorized choices",
    "overview": "问题和本机构授权概览|Question and permitted office overview",
    "job": "问题和单票授权信息|Question and permitted shipment summary",
    "notice": "问题和客户可见运输信息|Question and public movement facts",
    "offers": "问题和授权运价比较|Question and permitted rate comparison",
}
STATUSES = {
    "returned": "响应通过核对|Response validated",
    "failed": "处理失败|Failed",
    "stale": "资料已变|Source changed",
    "restricted": "授权已变|Access changed",
    "pending": "尚无结果|No result recorded",
}


# Never persist exception text, a provider response, arbitrary labels or tool arguments.
# Keep the legacy 'failure' field for analytics and clients that predate these codes.
PROVIDER_STAGES = {
    "timeout": "connection",
    "unavailable": "connection",
    "authentication": "service",
    "key_type": "service",
    "access": "service",
    "balance": "service",
    "limit": "service",
    "content": "service",
    "request": "service",
    "wrong_model": "response",
    "incomplete": "response",
    "invalid": "validation",
}
VALIDATION_STAGES = {
    "format": "response",
    "provider_message": "response",
    "json_content": "response",
    "plan_shape": "validation",
    "goal_shape": "validation",
    "goal_references": "validation",
    "menu_options": "validation",
    "goal_coverage": "validation",
    "passage_coverage": "validation",
    "tool": "intent",
    "parameters": "intent",
    "permission": "authorisation",
    "evidence": "verification",
    "conflict": "verification",
}


def failure_details(error, status):
    if status == "restricted":
        return dict(stage="authorisation", diagnostic="permission")
    if status == "stale":
        return dict(stage="verification", diagnostic="changed")
    failure = getattr(error, "provider_failure", None)
    if not isinstance(failure, str) or failure not in PROVIDER_STAGES:
        return dict(stage="processing", diagnostic="unknown")
    code = getattr(error, "diagnostic", None)
    if failure == "invalid" and isinstance(code, str) and code in VALIDATION_STAGES:
        return dict(failure=failure, stage=VALIDATION_STAGES[code], diagnostic=code)
    return dict(failure=failure, stage=PROVIDER_STAGES[failure], diagnostic=failure)


def current(request, source, version):
    if not Workspace.objects.filter(
        pk=request.workspace.pk, version=request.workspace.version
    ).exists():
        raise Conflict()
    if isinstance(source, Workspace):
        if source.pk != request.workspace.pk:
            raise PermissionDenied()
        return
    if (
        not type(source)
        .objects.filter(pk=source.pk, workspace=request.workspace, version=version)
        .exists()
    ):
        raise Conflict()


def outcome(ticket, status, measures):
    # An outcome is a system observation even if the operator lost access mid-call.
    Audit.objects.create(
        workspace_id=ticket.workspace_id,
        action="model_result",
        resource="audit",
        target=ticket.pk,
        label=f"AI-{ticket.pk}",
        changes={"status": status, **measures},
    )


@contextmanager
def invocation(request, source, purpose, scope, *, row=None, verify=None):
    if purpose not in PURPOSES or scope not in SCOPES or not providers.enabled(request.workspace):
        raise PermissionDenied()
    providers.check_recipient(request)
    version = source.version
    with finish(request, external=True):
        current(request, source, version)
        if verify is not None:
            verify()
        ticket = record_event(
            request,
            request.workspace,
            "model_request",
            purpose,
            purpose=purpose,
            scope=scope,
            provider=settings.AI_PROVIDER,
            model=providers.model(),
            member=request.member.pk,
            operator_version=request.member.version,
            source=source._meta.model_name,
            source_id=source.pk,
            version=version,
            **({"row": row} if row is not None else {}),
        )
    request.model_attempt = dict(
        id=ticket.pk,
        provider=settings.AI_PROVIDER,
        model=providers.model(),
        purpose=purpose,
        scope=scope,
    )
    measures = {}
    try:
        with observe() as measures:
            yield
        with finish(request, external=True):
            current(request, source, version)
            if verify is not None:
                verify()
            outcome(ticket, "returned", measures)
            request.model_attempt["status"] = "returned"
    except Exception as exc:
        status = "failed"
        if isinstance(exc, PermissionDenied):
            status = "restricted"
        elif isinstance(exc, Conflict):
            status = "stale"
        request.model_attempt["status"] = status
        details = failure_details(exc, status)
        measures.update(details)
        request.model_attempt.update(details)
        with transaction.atomic():
            if serving(writer=True):
                outcome(ticket, status, measures)
        raise
    finally:
        if not hasattr(request, "model_attempts"):
            request.model_attempts = []
        request.model_attempts.append({**request.model_attempt, **measures})


def describe(event):
    """Pair a scoped audit detail with its counterpart, never with a business payload."""
    records = Audit.objects.filter(workspace_id=event.workspace_id)
    ticket = event
    if event.action == "model_result" and event.resource == "audit":
        ticket = records.filter(pk=event.target, action="model_request").first()
    if (
        not ticket
        or ticket.action != "model_request"
        or ticket.resource != "workspace"
        or ticket.target != ticket.workspace_id
    ):
        return None
    result = (
        records.filter(resource="audit", target=ticket.pk, action="model_result")
        .order_by("-pk")
        .first()
    )
    data = ticket.changes
    return dict(
        id=ticket.pk,
        actor=ticket.user.username if ticket.user_id else "",
        start=ticket.created_at,
        end=result.created_at if result else None,
        purpose=PURPOSES.get(data["purpose"], data["purpose"]),
        scope=SCOPES.get(data["scope"], data["scope"]),
        status=STATUSES.get(result.changes["status"] if result else "pending", STATUSES["pending"]),
        model=data["model"],
        provider=data.get("provider", "openai"),
        failure=result.changes.get("failure") if result else None,
        stage=result.changes.get("stage") if result else None,
        diagnostic=result.changes.get("diagnostic") if result else None,
        usage=result.changes.get("usage") if result else None,
        estimate=result.changes.get("estimate") if result else None,
        elapsed_ms=result.changes.get("elapsed_ms") if result else None,
        served_model=result.changes.get("served_model") if result else None,
        source=data["source"],
        source_id=data["source_id"],
        version=data["version"],
    )
