# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Account for dispatch attempts, independently of what users do with a proposal."""

from django.utils import timezone

from ..access import LEADS
from ..application.model_calls import PURPOSES, SCOPES, STATUSES
from ..models import Audit, Role
from .definitions import Fact, Measure, Report, count, dim, extra, rate
from .query import chunks


def observations(ws, q):
    requests = (
        Audit.objects.filter(
            workspace=ws,
            resource="workspace",
            target=ws.pk,
            action="model_request",
            **q.window("created_at", True),
        )
        .select_related("user")
        .order_by("-created_at", "-pk")
        .iterator(chunk_size=300)
    )
    for batch in chunks(requests):
        results = {
            row.target: row
            for row in Audit.objects.filter(
                workspace=ws,
                resource="audit",
                target__in=[x.pk for x in batch],
                action="model_result",
            ).order_by("pk")
        }
        for request in batch:
            detail = request.changes
            result = results.get(request.pk)
            status = result.changes.get("status") if result else "pending"
            if status not in STATUSES:
                status = "pending"
            purpose, scope = detail["purpose"], detail["scope"]
            dimensions = dict(
                model_status=dim(status, STATUSES[status]),
                model_purpose=dim(purpose, PURPOSES.get(purpose)),
                model_scope=dim(scope, SCOPES.get(scope)),
                model_version=dim(detail["model"]),
                owner=dim(detail["member"], request.user.username if request.user_id else None),
            )
            values = {k: status == k for k in STATUSES}
            values["response_rate"] = None if status == "pending" else status == "returned"
            fields = [
                extra(
                    "发起时刻|Started",
                    timezone.localtime(request.created_at).isoformat(timespec="seconds"),
                ),
                extra("资料版本|Source version", detail["version"]),
            ]
            if result:
                fields.append(
                    extra(
                        "结束时刻|Finished",
                        timezone.localtime(result.created_at).isoformat(timespec="seconds"),
                        f"/audit/{result.pk}",
                    )
                )
            yield Fact(
                timezone.localdate(request.created_at),
                f"AI-{request.pk}",
                f"/audit/{request.pk}",
                dimensions,
                values,
                fields,
                source=dict(
                    model=detail["model"], status=status, result=result.changes if result else {}
                ),
            )


MODEL_USE = Report(
    "modeluse",
    "模型调用|Model requests",
    "按本机构发起日统计授权请求。返回后仍需复核，不能据此判断采纳、业务成效或服务商扣费。|Authorized attempts by local start date. Results do not measure adoption, business outcomes or provider charges.",
    {"requested": "调用发起日|Request date"},
    ("model_purpose", "model_status", "model_scope", "model_version", "owner"),
    (
        count(
            "requests",
            "模型调用次数|Model requests",
            "通过本地核对并准备发送的次数，含尚无结果的请求。|Authorized dispatch attempts including requests without a recorded result.",
        ),
        Measure(
            "returned",
            "模型响应通过核对次数|Validated model responses",
            note="返回时通过程序核对，仍需核实内容。|Passed application checks at return. The content still needs review.",
        ),
        Measure(
            "failed",
            "模型处理失败次数|Failed model requests",
            note="含连接失败、拒绝、无有效响应和返回格式错误。|Includes connection failures, refusals, incomplete responses and invalid output.",
        ),
        Measure("stale", "模型来源变化次数|Model requests with changed sources"),
        Measure("restricted", "模型授权变化次数|Model requests with changed access"),
        Measure(
            "pending",
            "模型尚无结果次数|Model requests without a recorded result",
            note="含尚未返回、进程中断或实例停写。|Includes requests still running or interrupted by a process stop or service pause.",
        ),
        rate(
            "response_rate",
            "模型响应通过率|Model response validation rate",
            "通过核对的响应数除以有结果的请求数。失效结果计入分母。|Validated responses divided by recorded results, including source and permission changes in the denominator.",
        ),
    ),
    observations,
    "model_purpose",
    "requests",
    commercial=True,
    roles=(*LEADS, Role.AUDITOR),
)
