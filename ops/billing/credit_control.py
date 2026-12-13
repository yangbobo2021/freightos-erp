# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review customer credit revisions and temporary authorizations for one job."""

from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from ..access import (
    FINANCE,
    LEADS,
    Conflict,
    next_number,
    record_event,
    revise,
    scoped,
)
from ..models import CURRENCIES, Audit, Customer, Shipment
from ..money import formatted, require_amount
from ..records import ReadRecords, ScopedKey, ensure_open, text_input
from . import exposure
from .models import CreditControl as Rule


class Revision(serializers.Serializer):
    customer = ScopedKey(queryset=Customer.objects.all())
    currency = serializers.ChoiceField(choices=CURRENCIES)
    kind = serializers.ChoiceField(choices=("limit", "hold", "retire"))
    ceiling = serializers.DecimalField(17, 3, min_value=Decimal(0), default=Decimal(0))
    grace_days = serializers.IntegerField(min_value=0, max_value=3650, default=0)
    expires = serializers.DateField(required=False)
    include_estimates = serializers.BooleanField(default=True)
    previous = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    evidence = serializers.CharField(max_length=300)
    reason = serializers.CharField(max_length=300)


def check_date(value):
    if not value or value < timezone.localdate():
        raise ValidationError("授信或例外的有效期不可早于今天。")


def create(req):
    form = Revision(data=req.data, context={"request": req})
    form.is_valid(raise_exception=True)
    d = dict(form.validated_data)
    c = d["customer"]
    code = d["currency"]
    active = Rule.objects.filter(workspace=req.workspace, customer=c, shipment=None, currency=code)
    old = active.filter(state="active").first()
    if (old.pk if old else None) != d.pop("previous", None) or active.filter(
        state="review"
    ).exists():
        raise Conflict("同币种已存在待审申请或生效条件发生变化，请重新核对。")
    if d["kind"] == "retire" and not old:
        raise ValidationError("没有可停用的授信条件。")
    if d["kind"] == "limit":
        check_date(d.get("expires"))
        if not c.active:
            raise ValidationError("请核对客户状态。")
        d["ceiling"] = require_amount(d["ceiling"], code, positive=False)
    else:
        d.update(ceiling=Decimal(0), include_estimates=True, grace_days=0, expires=None)
    o = Rule(
        workspace=req.workspace,
        customer_name=c.name,
        number=next_number(req.workspace, "CL"),
        applicant=req.member,
        previous=old,
        **d,
    )
    o.exposure = current(o)
    o.save()
    record_event(req, o, "submit", kind=o.kind, customer=c.number, currency=code, ceiling=o.ceiling)
    return o


def current(o):
    if not o.shipment_id:
        values = exposure.charges(o.workspace, [o.customer_id])
        return exposure.measure(values[(o.customer_id, o.currency)], o.currency, o)
    return next(
        (
            x
            for x in exposure.evaluate(o.workspace, [o.shipment])[o.shipment_id][o.gate]
            if x["currency"] == o.currency
        ),
        None,
    )


def exception(req, policy):
    if policy.state != "active" or policy.shipment_id:
        raise Conflict()
    j = scoped(req, Shipment, req.data.get("shipment"))
    ensure_open(j)
    if j.customer_id != policy.customer_id:
        raise ValidationError("授信客户与委托客户不同。")
    gate = serializers.ChoiceField(choices=exposure.GATES).run_validation(req.data.get("gate"))
    expires = serializers.DateField().run_validation(req.data.get("expires"))
    check_date(expires)
    o = Rule(
        workspace=req.workspace,
        customer=policy.customer,
        customer_name=policy.customer.name,
        currency=policy.currency,
        number=next_number(req.workspace, "CX"),
        kind="exception",
        gate=gate,
        applicant=req.member,
        expires=expires,
        shipment=j,
        reason=text_input(req, "reason"),
        evidence=text_input(req, "evidence"),
        previous=policy,
    )
    o.exposure = current(o)
    if not o.exposure or not o.exposure["stopped"]:
        raise ValidationError("此单票在该环节没有待处理的限制。")
    o.save()
    record_event(req, o, "exception", job=j.number, gate=gate, expires=expires)
    return o


def decide(req, o):
    if o.state != "review":
        raise Conflict()
    if o.applicant.user_id == req.user.pk:
        raise PermissionDenied("申请人不能自行复核授信。")
    approve = serializers.BooleanField().run_validation(req.data.get("approve"))
    opinion = text_input(req, "opinion")
    basis = current(o)
    state = "rejected"
    if approve:
        if o.customer.name != o.customer_name or (o.previous and o.previous.state != "active"):
            raise Conflict("客户或授信条件已变更，请重新申请。")
        if o.kind in ("limit", "exception"):
            check_date(o.expires)
            if not o.customer.active:
                raise ValidationError("请核对客户状态。")
        state = "active"
        if o.shipment_id:
            ensure_open(o.shipment)
            if not basis or not basis["stopped"] or not exposure.covered(o.exposure, basis):
                raise Conflict("授信占用或限制已变化，请核对后重新申请。")
            for earlier in Rule.objects.filter(
                workspace=req.workspace,
                shipment=o.shipment,
                currency=o.currency,
                state="active",
                gate=o.gate,
            ):
                revise(earlier, state="superseded")
        else:
            if o.previous:
                revise(o.previous, state="superseded")
                for prior in o.previous.changes.filter(
                    kind="exception", state__in=("active", "review")
                ):
                    revise(prior, state="superseded")
            if o.kind == "retire":
                state = "retired"
    revise(
        o,
        state=state,
        reviewer=req.member,
        opinion=opinion,
        reviewed_at=timezone.now(),
        decision_basis=basis or {},
    )
    record_event(req, o, state, opinion=opinion, customer=o.customer.number, previous=o.previous_id)


def dataset(o, detail=False, current_view=None):
    data = dict(
        id=o.pk,
        number=o.number,
        version=o.version,
        state=o.state,
        kind=o.kind,
        customer=o.customer_id,
        customer_name=o.customer_name,
        customer_number=o.customer.number,
        currency=o.currency,
        ceiling=formatted(o.ceiling, o.currency),
        include_estimates=o.include_estimates,
        grace_days=o.grace_days,
        expires=o.expires,
        gate=o.gate,
        shipment=o.shipment_id,
        job=o.shipment.number if o.shipment_id else "",
        previous=o.previous_id,
        previous_number=o.previous.number if o.previous else "",
        applicant=o.applicant.user.username,
        reviewer=o.reviewer.user.username if o.reviewer else "",
        created_at=o.created_at,
        reviewed_at=o.reviewed_at,
        expired=bool(o.expires and o.expires < timezone.localdate()),
        current=current_view,
    )
    if detail:
        data.update(
            reason=o.reason,
            evidence=o.evidence,
            opinion=o.opinion,
            exposure=o.exposure,
            decision_basis=o.decision_basis,
        )
        data["current"] = current(o)
        data["withdrawal"] = None
        if o.state in ("revoked", "cancelled"):
            event = (
                Audit.objects.filter(
                    workspace=o.workspace,
                    resource="creditcontrol",
                    target=o.pk,
                    action__in=["revoke", "cancel"],
                )
                .select_related("user")
                .last()
            )
            if event:
                data["withdrawal"] = dict(
                    actor=event.user.username, reason=event.changes["reason"], at=event.created_at
                )
        data["changes"] = [
            dict(
                id=r.pk,
                number=r.number,
                kind=r.kind,
                state=r.state,
                job=r.shipment.number if r.shipment else "",
            )
            for r in o.changes.select_related("shipment").order_by("-id")
        ]
    return data


class Output(serializers.BaseSerializer):
    def to_representation(self, instance):
        return dataset(instance, detail=True)


class CreditControls(ReadRecords):
    commercial_only = True
    write_roles = FINANCE
    serializer_class = Output
    queryset = Rule.objects.select_related(
        "workspace", "customer", "applicant__user", "reviewer__user", "previous", "shipment"
    )
    search_fields = (
        "number",
        "customer__number",
        "customer__name",
        "customer_name",
        "shipment__number",
    )
    filters = {
        "customer": "customer_id",
        "shipment": "shipment_id",
        "currency": "currency",
        "state": "state",
        "kind": "kind",
    }

    def list(self, request):
        q = self.filter_queryset(self.get_queryset())
        if request.query_params.get("pending") == "1":
            q = q.filter(state="review").exclude(applicant=request.member)
        if request.query_params.get("live") == "1":
            q = q.filter(state="active", shipment=None)
        rows = self.paginate_queryset(q)
        entries = exposure.charges(
            request.workspace, {o.customer_id for o in rows if not o.shipment_id}
        )
        result = []
        for o in rows:
            now = (
                exposure.measure(entries[(o.customer_id, o.currency)], o.currency, o)
                if not o.shipment_id and o.state in ("active", "review")
                else None
            )
            result.append(dataset(o, current_view=now))
        return self.get_paginated_response(result)

    @action(detail=True, methods=["get"])
    def charges(self, request, pk=None):
        o = self.get_object()
        rows = exposure.charges(request.workspace, [o.customer_id])[(o.customer_id, o.currency)]
        return self.get_paginated_response(
            [exposure.amount_view(c) for c in self.paginate_queryset(rows)]
        )

    def create(self, request):
        return Response(dataset(create(request), detail=True), status=201)

    @action(detail=True, methods=["post"])
    def exception(self, request, pk=None):
        return Response(dataset(exception(request, self.get_object()), detail=True), status=201)

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        o = self.get_object()
        decide(request, o)
        return self.saved(o)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        o = self.get_object()
        if o.state != "review" or (
            o.applicant != request.member and request.member.role not in LEADS
        ):
            raise ValidationError("只能由申请人或主管撤回待审记录。")
        note = text_input(request, "reason")
        revise(o, state="cancelled", opinion=note)
        record_event(request, o, "cancel", reason=note)
        return self.saved(o)

    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        o = self.get_object()
        if o.state != "active" or o.kind != "exception":
            raise Conflict()
        reason = text_input(request, "reason")
        revise(o, state="revoked")
        record_event(request, o, "revoke", reason=reason)
        return self.saved(o)
