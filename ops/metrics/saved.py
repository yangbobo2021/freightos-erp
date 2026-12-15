# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Member preferences and role-targeted report definitions. Always apply live authorization."""

import unicodedata
from datetime import timedelta

from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import product
from ..access import (
    COMMERCIAL,
    FINANCE,
    LEADS,
    STAFF,
    Conflict,
    Scoped,
    check_version,
    positive_id,
    record_event,
    require,
    revise,
)
from ..models import Role
from .models import AnalysisView
from .query import TRANSPORT_KEYS
from .valuation import REVIEW
from .views import READERS, REPORTS, validated, visible

WINDOWS = {
    "fixed": "固定日期|Fixed dates",
    "day": "今天|Today",
    "week": "近 7 天|Last 7 days",
    "month": "近 30 天|Last 30 days",
    "quarter": "近 90 天|Last 90 days",
    "year": "近 365 天|Last 365 days",
    "mtd": "本月至今|Month to date",
    "prev": "上个自然月|Previous month",
    "next": "未来 30 天|Next 30 days",
}
PRESETS = {
    "exceptions": (
        "逾期待办按负责人|Overdue tasks by owner",
        "quarter",
        dict(report="tasks", group="owner", metric="overdue", f_state="overdue"),
    ),
    "arrivals": (
        "抵港逾期待登记|Overdue arrival records",
        "month",
        dict(
            report="service",
            by="eta",
            group="destination",
            metric="missing_arr",
            include="positive",
        ),
    ),
    "air": (
        "空运待确认舱位|Air bookings awaiting confirmation",
        "month",
        dict(report="air", group="carrier", metric="waiting", include="positive"),
    ),
    "sailings": (
        "海运逾期缺抵港回执|Overdue vessel arrival evidence",
        "month",
        dict(
            report="sailings", by="eta", group="carrier", metric="arr_missing", include="positive"
        ),
    ),
    "ocean": (
        "待确认海运预约|Open ocean bookings",
        "next",
        dict(report="forward", group="carrier", metric="open", include="positive"),
    ),
    "delayed-carriage": (
        "委托到期未签收|Overdue carrier handovers",
        "month",
        dict(report="carriage", by="due_at", group="carrier", metric="overdue", include="positive"),
    ),
    "carrier-variance": (
        "承运成本超出核定|Carrier costs above approval",
        "month",
        dict(
            report="carriercost", by="posted", group="carrier", metric="delta", include="positive"
        ),
    ),
    "imports": (
        "进口流向|Inbound volume",
        "month",
        dict(report="volume", group="from_country", metric="jobs", f_direction="import"),
    ),
    "volume": (
        "本月货量与客户|Volume by customer this month",
        "mtd",
        dict(report="volume", group="customer", metric="jobs"),
    ),
    "revenue": (
        "客户毛利与亏损票|Customer profit and loss-making jobs",
        "mtd",
        dict(report="profit", group="customer", metric="profit", sort="low", include="negative"),
    ),
    "feecheck": (
        "签收后漏录费用|Missing charges after delivery",
        "month",
        dict(report="feecheck", by="deliver", group="fee_gap", metric="gaps", include="positive"),
    ),
    "billing": (
        "签收待开与制单进度|Delivered charges awaiting billing",
        "month",
        dict(
            report="billflow",
            by="deliver",
            group="billing_phase",
            metric="unbilled",
            include="positive",
        ),
    ),
    "variance": (
        "应付较预估增加|AP bills above estimate",
        "mtd",
        dict(
            report="costs",
            by="issued",
            group="party",
            metric="variance",
            f_side="AP",
            include="positive",
        ),
    ),
    "cash": (
        "逾期应收趋势|Overdue receivables",
        "quarter",
        dict(report="aging", group="party", metric="overdue", include="positive", grain="week"),
    ),
    "sales": (
        "分线路报价转化|Conversion by lane",
        "quarter",
        dict(report="quotes", group="lane", metric="conversion"),
    ),
}


def starters(role):
    if role in LEADS:
        return ("exceptions", "revenue", "sales", "cash", "billing", "feecheck")
    if role in FINANCE or role == Role.AUDITOR:
        return ("cash", "billing", "variance", "revenue", "carrier-variance", "feecheck")
    if role in COMMERCIAL:
        return ("sales", "volume", "revenue")
    if role == Role.CUSTOMS:
        return ("imports", "arrivals", "exceptions")
    if role == Role.DISPATCH:
        return ("delayed-carriage", "arrivals", "exceptions", "air", "ocean")
    if role == Role.VIEWER:
        return ("volume", "imports", "arrivals")
    return ("exceptions", "arrivals", "air", "ocean")


def adjusted(window, params, today):
    data = dict(params)
    if window == "fixed":
        return data
    length = {"day": 1, "week": 7, "month": 30, "quarter": 90, "year": 365}
    if window in length:
        start, end = today - timedelta(days=length[window] - 1), today
    elif window == "prev":
        end = today.replace(day=1) - timedelta(days=1)
        start = end.replace(day=1)
    elif window == "mtd":
        start, end = today.replace(day=1), today
    else:
        start, end = today, today + timedelta(days=29)
    data.update(from_on=str(start), through=str(end))
    data.pop("slice", None)
    return data


def shortcuts(role, today):
    return [
        dict(title=title, window=w, params=adjusted(w, args, today))
        for key in starters(role)
        for title, w, args in (PRESETS[key],)
    ]


def allowed(params, role):
    spec = next((s for s in REPORTS if s.key == params.get("report")), None)
    return bool(
        spec
        and role in READERS
        and spec.available(role, role in COMMERCIAL)
        and (not params.get("sheet") or role in REVIEW)
    )


def current_definition(request, params):
    if "concept" in params:
        from ..explore.concepts import HIDDEN
        from ..explore.publication import guard_report

        try:
            guard_report(request, params["concept"])
        except HIDDEN:
            return False
    return True


def accessible(request):
    member = request.member
    access = Q(author=member, owner_role=member.role, audience="")
    if member.role in LEADS:
        access |= ~Q(audience="")
    else:
        access |= Q(audience=member.role, author__active=True, author__role__in=LEADS)
    return (
        AnalysisView.objects.filter(access, workspace=request.workspace, archived=False)
        .select_related("author__user")
        .order_by("audience", "title_key", "pk")
    )


def detail(row, request, today):
    role = request.member.role
    audience = row.audience
    live = not audience or (row.author.active and row.author.role in LEADS)
    return dict(
        id=row.pk,
        title=row.title,
        version=row.version,
        window=row.window,
        audience=audience,
        author=row.author.user.username,
        active=live,
        params=adjusted(row.window, row.params, today),
        can_edit=role in LEADS if audience else row.author_id == request.member.pk,
    )


class Definition(serializers.Serializer):
    title = serializers.CharField(max_length=80)
    window = serializers.ChoiceField(choices=tuple(WINDOWS), default="fixed")
    audience = serializers.ChoiceField(choices=("", *READERS), default="", allow_blank=True)
    params = serializers.DictField(
        child=serializers.CharField(max_length=320, trim_whitespace=False, allow_blank=True)
    )


def prepare(request, current):
    form = Definition(data=request.data)
    form.is_valid(raise_exception=True)
    values = form.validated_data
    role = request.member.role
    recipient = values["audience"]
    if recipient:
        require(request, LEADS)
        if recipient not in product.roles(request.workspace):
            raise ValidationError("该岗位尚未启用。")
    if current and bool(current.audience) != bool(recipient):
        raise ValidationError("如需调整个人与岗位可见范围，请另存。")
    initial = values["params"]
    if TRANSPORT_KEYS.intersection(initial):
        raise ValidationError("只能保存分析筛选和下钻条件。")
    window = values["window"]
    if window != "fixed" and initial.get("slice"):
        raise ValidationError("日期点下钻仅适用于固定期间。")
    q = validated(request, adjusted(window, initial, timezone.localdate()))
    final = {k: v for k, v in {**q.scope(), **q.selection()}.items() if v}
    if window != "fixed":
        for key in ("from_on", "through"):
            final.pop(key, None)
    if not final.get("sheet"):
        final.pop("valuation_on", None)
    if recipient and not allowed(final, recipient):
        raise ValidationError("接收岗位没有此报表或估值依据的查看权限。")
    key = unicodedata.normalize("NFKC", values["title"]).strip().casefold()
    if not key or len(key) > 255:
        raise ValidationError("请使用清晰简短的名称。")
    existing = AnalysisView.objects.filter(
        workspace=request.workspace, audience=recipient, archived=False, title_key=key
    )
    if not recipient:
        existing = existing.filter(author=request.member, owner_role=role)
    if current:
        existing = existing.exclude(pk=current.pk)
    if existing.exists():
        raise Conflict("同一范围内已有此名称的视图。")
    return dict(values, params=final, title_key=key, author=request.member, owner_role=role)


class SavedViews(Scoped, APIView):
    write_roles = STAFF

    def get(self, request):
        visible(request)
        today = timezone.localdate()
        role = request.member.role
        rows = [
            detail(r, request, today)
            for r in accessible(request)
            if allowed(r.params, role) and current_definition(request, r.params)
        ]
        return Response(
            dict(
                windows=WINDOWS,
                presets=shortcuts(role, today),
                results=rows,
                may_save=role in STAFF,
                roles=[r for r in product.roles(request.workspace) if r in READERS]
                if role in LEADS
                else [],
            )
        )

    def post(self, request):
        action = serializers.ChoiceField(choices=("create", "update", "archive")).run_validation(
            request.data.get("action", "create")
        )
        current = None
        if action != "create":
            current = get_object_or_404(accessible(request), pk=positive_id(request.data.get("id")))
            if current.audience:
                require(request, LEADS)
            check_version(request, current)
        if action == "archive":
            revise(current, archived=True)
        else:
            values = prepare(request, current)
            if current:
                revise(current, **values)
            else:
                current = AnalysisView.objects.create(workspace=request.workspace, **values)
        record_event(
            request,
            current,
            "view_" + action,
            version=current.version,
            audience=current.audience,
            report=current.params["report"],
        )
        if action == "archive":
            return Response(dict(id=current.pk, archived=True))
        return Response(
            detail(current, request, timezone.localdate()),
            status=201 if action == "create" else 200,
        )
