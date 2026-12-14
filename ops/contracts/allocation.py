# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Advisory planning stays read-only. Authorised confirmation only reserves capacity."""

from django.core import signing
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import SALES, Conflict, Scoped, next_number, record_event, require, revise
from ..boards.forms import search
from ..boards.freight import amount_text as fmt
from ..boards.freight import canonical_digest, ensure
from ..models import CURRENCIES
from ..report_read import consistent_read
from . import optimizer, options, space
from .models import AllocationPlan, TariffRevision

SALT = "contract-capacity.v1"
LIFETIME = 900


class Line(serializers.Serializer):
    shipment = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    version = serializers.IntegerField(min_value=1, required=False)
    deadline = serializers.DateField(allow_null=True, default=None)
    priority = serializers.BooleanField(default=False)
    skip = serializers.BooleanField(default=False)
    pin = serializers.IntegerField(min_value=1, max_value=2**63 - 1, allow_null=True, default=None)
    reason = serializers.CharField(max_length=300, allow_blank=True, default="")

    def validate(self, attrs):
        ensure(not (attrs["pin"] and attrs["skip"]), "同一单票不能同时指定和暂缓。")
        ensure(
            not (attrs["pin"] or attrs["skip"]) or attrs["reason"],
            "指定协议或暂缓单票时请填写理由。",
        )
        attrs["deadline"] = options.stamp(attrs["deadline"])
        return attrs


class Criteria(serializers.Serializer):
    jobs = Line(many=True, min_length=1, max_length=options.MAX_JOBS)
    strategy = serializers.ChoiceField(choices=tuple(options.STRATEGIES), default="cost")
    currency = serializers.ChoiceField(choices=CURRENCIES)

    def validate_jobs(self, rows):
        ensure(len({r["shipment"] for r in rows}) == len(rows), "请勿重复选取单票。")
        return sorted(rows, key=lambda r: r["shipment"])


class Decision(serializers.Serializer):
    ticket = serializers.CharField(max_length=60000)
    checked = serializers.BooleanField()
    evidence = serializers.CharField(max_length=300)


def actor(req):
    return [
        req.workspace.pk,
        req.workspace.version,
        req.member.pk,
        req.member.role,
        req.member.version,
    ]


def propose(workspace, data, *, verify=None):
    refs = {line["shipment"] for line in data["jobs"]}
    jobs = (
        options.pending(workspace)
        .prefetch_related("legs", "carrier_orders", "sea_parts__booking__consol")
        .in_bulk(refs)
    )
    if set(jobs) != refs:
        if verify:
            raise Conflict()
        raise NotFound("单票不可用、已有预留或不在待分配范围。")
    for line in data["jobs"]:
        if line.get("version") and jobs[line["shipment"]].version != line["version"]:
            raise Conflict()
    rows, quotas, balances = options.evaluate(workspace, data, jobs)
    if verify is None:
        picks, status, stages = optimizer.solve(
            rows, quotas, balances, data["strategy"], data["currency"]
        )
    else:
        picks, status, stages = dict(verify["picks"]), verify["status"], verify["stages"]
    summary = optimizer.explain(rows, picks, quotas, balances, status, data["currency"])
    result = dict(
        algorithm=optimizer.ALGORITHM,
        as_of=str(timezone.localdate()),
        status=status,
        strategy=data["strategy"],
        currency=data["currency"],
        stages=stages,
        summary=summary,
        rows=rows,
    )
    return result, picks, quotas, jobs


def restore(req, ticket):
    try:
        data = signing.loads(ticket, salt=SALT, max_age=LIFETIME)
    except (signing.BadSignature, ValueError) as exc:
        raise Conflict("承运分配方案已过期或有变化，请重新计算。") from exc
    if data["actor"] != actor(req):
        raise Conflict()
    result, picks, quotas, jobs = propose(req.workspace, data["criteria"], verify=data)
    if not picks or data["digest"] != canonical_digest(result):
        raise Conflict("协议、交期或可用运力有变化，请重新计算。")
    return result, quotas, jobs, data["digest"]


def reserve(req, plan, job, quota, chosen):
    balance = space.Balance(quota.pool)
    remaining = balance.available(quota)
    amount = optimizer.demand(chosen)
    if amount > remaining:
        raise Conflict()
    # The proposal is a simultaneous view. Save each draw with its own
    # before/after balances in the transaction's actual order.
    projection = dict(
        chosen["projection"],
        remaining=fmt(remaining),
        after=fmt(remaining - amount),
        protected=fmt(balance.reserved[quota.pk]),
        allocation=dict(
            plan=plan.number,
            tariff=chosen["tariff"],
            buy=chosen["buy"],
            currency=plan.currency,
            lines=chosen["lines"],
            cargo=[job.quantity, fmt(job.weight), fmt(job.volume)],
            strategy=plan.strategy,
        ),
    )
    draw = space.draw(req, quota, job, projection, plan.evidence, plan=plan)
    revise(job)
    return draw


class Preview(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request):
        require(request, SALES)
        form = Criteria(data=request.data)
        form.is_valid(raise_exception=True)
        criteria = form.validated_data
        result, picks, _, _ = propose(request.workspace, criteria)
        ticket = ""
        if picks:
            ticket = signing.dumps(
                dict(
                    actor=actor(request),
                    criteria=criteria,
                    picks=sorted(picks.items()),
                    status=result["status"],
                    stages=result["stages"],
                    digest=canonical_digest(result),
                ),
                salt=SALT,
                compress=True,
            )
        return Response(dict(proposal=result, valid_seconds=LIFETIME, ticket=ticket))


class Capacity(Scoped, APIView):
    write_roles = SALES

    @consistent_read
    def get(self, request):
        require(request, SALES)
        params = request.query_params
        q = options.pending(request.workspace)
        if params.get("shipment"):
            key = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(
                params["shipment"]
            )
            q = q.filter(pk=key)
        term = serializers.CharField(max_length=120, allow_blank=True).run_validation(
            params.get("q", "")
        )
        q = search(
            q,
            (
                "number",
                "customer__name",
                "hbl",
                "booking",
                "reference",
                "origin",
                "destination",
                "goods",
            ),
            term,
        )
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            params.get("page", 1)
        )
        offset = (page - 1) * 20
        today = timezone.localdate()
        currencies = list(
            TariffRevision.objects.filter(
                workspace=request.workspace,
                state="active",
                quota__state="active",
                quota__pool__state="active",
                rate__active=True,
                rate__valid_from__lte=today,
                rate__valid_until__gte=today,
            )
            .order_by("rate__currency")
            .values_list("rate__currency", flat=True)
            .distinct()
        )
        return Response(
            dict(
                rows=[
                    options.describe(j) for j in q.order_by("ready_on", "id")[offset : offset + 20]
                ],
                page=page,
                total=q.count(),
                limit=options.MAX_JOBS,
                currencies=currencies,
                currency=currencies[0] if len(currencies) == 1 else request.workspace.base_currency,
            )
        )

    def post(self, request):
        form = Decision(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        ensure(request.data.get("checked") is True, "请确认已核对承运协议、未分配业务与占用依据。")
        result, quotas, jobs, digest = restore(request, d["ticket"])
        plan = AllocationPlan.objects.create(
            workspace=request.workspace,
            actor=request.member,
            number=next_number(request.workspace, "ACP"),
            strategy=result["strategy"],
            currency=result["currency"],
            summary=result["summary"],
            proposal=result,
            evidence=d["evidence"],
            digest=digest,
        )
        draws = []
        for row in result["rows"]:
            if row["choice"] is None:
                continue
            chosen = next(o for o in row["options"] if o["id"] == row["choice"])
            draw = reserve(request, plan, jobs[row["id"]], quotas[row["choice"]], chosen)
            draws.append(dict(id=draw.pk, number=draw.number, shipment=draw.shipment_id))
        record_event(
            request,
            plan,
            "allocate",
            draws=[d["number"] for d in draws],
            digest=digest,
            evidence=plan.evidence,
        )
        return Response(
            dict(
                id=plan.pk, number=plan.number, draws=draws, link=f"/work/capacity-plans/{plan.pk}"
            ),
            status=201,
        )
