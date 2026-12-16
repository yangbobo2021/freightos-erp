# SPDX-FileCopyrightText: 2026 yangbobo2021
from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from ..access import LEADS, SALES, Conflict, positive_id
from ..models import Membership
from ..movement import Mode
from ..records import CreateRecords, RecordSerializer, ScopedKey
from ..report_read import consistent_read
from . import service
from .models import OPEN, Opportunity


def upcoming(value):
    if value < timezone.localdate():
        raise ValidationError("请为下一步选择今天或以后的日期。")
    return value


def rep(member):
    if not service.rep_ok(member):
        raise ValidationError("请指定有效的销售负责人。")
    return member


def person(member):
    return member.user.get_full_name() or member.user.get_username()


class OpportunityForm(RecordSerializer):
    owner_name = serializers.SerializerMethodField()
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    can_follow = serializers.SerializerMethodField()
    offers_open = serializers.IntegerField(read_only=True, default=0)
    validate_next_on = staticmethod(upcoming)
    validate_owner = staticmethod(rep)

    class Meta(RecordSerializer.Meta):
        model = Opportunity
        read_only_fields = (
            *RecordSerializer.Meta.read_only_fields,
            "phase",
            "closed_at",
            "outcome",
            "contract",
            "shipment",
        )
        extra_kwargs = {"owner": {"required": False}, "enquiry": {"validators": []}}

    def get_owner_name(self, obj):
        return person(obj.owner)

    def get_can_follow(self, obj):
        return service.rep_ok(obj.owner)

    def validate(self, attrs):
        req = self.context["request"]
        if source := attrs.get("enquiry"):
            case = getattr(source, "rfq", None)
            if case and case.owner and service.rep_ok(case.owner):
                attrs.setdefault("owner", case.owner)
                if attrs["owner"] != case.owner and req.member != case.owner:
                    from ..access import require

                    require(req, LEADS)
        attrs.setdefault("owner", rep(req.member))
        customer = attrs["customer"]
        if not customer.active:
            raise ValidationError("客户已停用。")
        if "customer_version" in self.initial_data:
            service.stale(self.initial_data, "customer_version", customer)
        if mail := attrs.get("enquiry"):
            service.stale(self.initial_data, "enquiry_version", mail)
            if (
                not mail.reviewed_by_id
                or mail.state not in ["reviewed", "quoted"]
                or mail.customer_id != customer.pk
            ):
                raise ValidationError("请先复核委托及委托客户。")
            if Opportunity.objects.filter(enquiry=mail).exists():
                raise Conflict("该委托已有销售机会，请从原记录继续。")
        return attrs


class Touch(serializers.Serializer):
    kind = serializers.ChoiceField(
        choices=["qualify", "call", "visit", "message", "handover", "reopen", "note"]
    )
    owner = ScopedKey(queryset=Membership.objects.all(), required=False)
    mode = serializers.ChoiceField(choices=Mode.choices, allow_blank=True, required=False)
    requirement = serializers.CharField(max_length=1200, required=False)
    commitment = serializers.CharField(max_length=800, allow_blank=True, required=False)
    evidence = serializers.CharField(max_length=1200)
    target_on = serializers.DateField(required=False, allow_null=True)
    next_step = serializers.CharField(max_length=240)
    next_on = serializers.DateField(validators=[upcoming])
    validate_owner = staticmethod(rep)


def trail(item, earlier):
    query = item.events.select_related("actor__user", "portal")
    if earlier:
        query = query.filter(pk__lt=positive_id(earlier))
    events = list(query[:31])
    return dict(
        events=[
            dict(
                id=e.pk,
                actor=person(e.actor) if e.actor else e.portal.contact + " · " + e.portal.number,
                at=e.created_at,
                kind=e.kind,
                evidence=e.evidence,
                before=e.before,
                after=e.after,
                facts=e.facts,
            )
            for e in events[:30]
        ],
        earlier=events[29].pk if len(events) > 30 else None,
    )


def instant(value):
    d = serializers.DateField().run_validation(value)
    if not date(1900, 1, 1) <= d < date(9999, 12, 31):
        raise ValidationError("请核对日期。")
    return timezone.make_aware(datetime.combine(d, time.min))


class Opportunities(CreateRecords):
    commercial_only = True
    write_roles = SALES
    action_roles = {"sign": LEADS}
    prefix = "OP"
    queryset = Opportunity.objects.select_related("customer", "owner__user", "enquiry").defer(
        "enquiry__original", "enquiry__body"
    )
    serializer_class = OpportunityForm
    filters = {
        "customer": "customer_id",
        "owner": "owner_id",
        "enquiry": "enquiry_id",
        "mode": "mode",
        "shipment": "shipment_id",
    }
    search_fields = (
        "number",
        "customer__name",
        "title",
        "source",
        "enquiry__number",
        "shipment__number",
        "requirement",
    )
    order = ("next_on", "-id")

    def perform_create(self, serializer):
        super().perform_create(serializer)
        service.start(self.request, serializer.instance)
        serializer.instance.offers_open = service.unresolved(serializer.instance).count()

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .annotate(
                offers_open=Count("offers", filter=~Q(offers__quote__state__in=["void", "won"]))
            )
        )

    @consistent_read
    def list(self, request):
        params = request.query_params
        pool = self.filter_queryset(self.queryset.filter(workspace=request.workspace))
        start = instant(params["since"]) if params.get("since") else None
        last = instant(params["until"]) if params.get("until") else None
        if start and last and start > last:
            raise ValidationError("结束日期不得早于起始日期。")
        if start:
            pool = pool.filter(created_at__gte=start)
        if last:
            stop = timezone.make_aware(datetime.combine(last.date() + timedelta(days=1), time.min))
            pool = pool.filter(created_at__lt=stop)
        if params.get("mine") == "1":
            pool = pool.filter(owner=request.member)
        phase = params.get("phase") or "open"
        phases = (*OPEN, "won", "lost")
        conditions = {
            "all": Q(),
            "open": Q(phase__in=OPEN),
            "late": Q(phase__in=OPEN, next_on__lt=timezone.localdate()),
            "orphaned": Q(phase__in=OPEN) & service.orphaned(),
            **{k: Q(phase=k) for k in phases},
        }
        if phase not in conditions:
            raise ValidationError("请核对机会阶段。")
        stats = pool.aggregate(
            **{
                k: Count("id", filter=condition if k != "all" else None)
                for k, condition in conditions.items()
            }
        )
        outcome = stats["won"] + stats["lost"]
        stats["win_rate"] = round(100 * stats["won"] / outcome, 1) if outcome else None
        query = self.get_queryset().filter(pk__in=pool.filter(conditions[phase]).values("pk"))
        if phase in ("won", "lost", "all"):
            query = query.order_by("-updated_at", "-pk")
        results = self.get_serializer(self.paginate_queryset(query), many=True).data
        response = self.get_paginated_response(results)
        response.data.update(stats=stats, as_of=timezone.localdate())
        return response

    @consistent_read
    def retrieve(self, request, pk=None):
        item = self.get_object()
        data = self.get_serializer(item).data
        data.update(offers=[service.summary(q) for q in service.offers(item)], **trail(item, None))
        if item.enquiry_id:
            e = item.enquiry
            data.update(
                mail=dict(
                    id=e.pk, number=e.number, version=e.version, state=e.state, fields=e.fields
                )
            )
        return Response(data)

    @action(detail=True)
    def history(self, request, pk=None):
        return Response(trail(self.get_object(), request.query_params.get("earlier")))

    @action(detail=True)
    def agreements(self, request, pk=None):
        item = self.get_object()
        service.active(item)
        q = service.agreements(item)
        if term := request.query_params.get("q", "").strip()[:100]:
            q = q.filter(
                Q(quota__number__icontains=term)
                | Q(rate__carrier__icontains=term)
                | Q(rate__origin__icontains=term)
                | Q(rate__destination__icontains=term)
            )
        return Response([service.terms(v) for v in q[:30]])

    @action(detail=True, methods=["post"])
    def follow(self, request, pk=None):
        item = self.get_object()
        form = Touch(data=request.data, context={"request": request})
        form.is_valid(raise_exception=True)
        service.activity(request, item, dict(form.validated_data))
        return self.saved(item)

    @action(detail=True, methods=["post"])
    def attach(self, request, pk=None):
        item = self.get_object()
        service.link_quote(request, item)
        return self.saved(item)

    @action(detail=True, methods=["post"])
    def loss(self, request, pk=None):
        item = self.get_object()
        service.loss(request, item)
        return self.saved(item)

    @action(detail=True, methods=["post"])
    def sign(self, request, pk=None):
        item = self.get_object()
        service.sign(request, item)
        return self.saved(item)
