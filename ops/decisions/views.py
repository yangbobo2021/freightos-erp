# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Company-scoped decision, review, re-planning and feedback endpoints."""

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from ..access import DESK, FINANCE, LEADS, SALES, STAFF, Scoped, record_event, require, revise
from ..application.advice import visible
from ..application.model_calls import invocation
from ..application.review import finish
from ..extraction import MAIL_KEYS
from ..models import Brief, Enquiry, Shipment
from ..reading import provider
from ..records import ReadRecords, text_input
from ..report_read import consistent_read
from . import referrals
from .actions import execute, propose, withdraw
from .intake import resolve_subject, source_digest, source_text, validate_payload


class BriefSummary(serializers.ModelSerializer):
    author = serializers.CharField(source="actor.user.username")
    reviewer = serializers.CharField(source="selected_by.user.username", default="")
    quote_state = serializers.CharField(source="quote.state", default="")
    task_complete = serializers.SerializerMethodField()
    task_number = serializers.CharField(source="task.number", default="")
    quote_number = serializers.CharField(source="quote.number", default="")

    class Meta:
        model = Brief
        exclude = (
            "workspace",
            "previous",
            "inputs",
            "instruction",
            "signature",
            "brief",
            "rationale",
            "feedback",
        )

    def get_task_complete(self, obj):
        return bool(obj.state == "done" and obj.task_id and obj.task.completed_at)


class BriefDetail(BriefSummary):
    assessed = serializers.SerializerMethodField()

    def get_assessed(self, obj):
        return obj.assessments.exists()

    assignment = serializers.SerializerMethodField()
    replacement_id = serializers.IntegerField(source="replacement.pk", default=None)

    def get_assignment(self, obj):
        return referrals.summary(self.context["request"], obj)

    def to_representation(self, obj):
        data = super().to_representation(obj)
        req = self.context["request"]
        data["brief"] = {key: value for key, value in data["brief"].items() if key != "_watch"}
        goal = data["brief"].get("objective", {})
        hints = goal.get("learning") or {}
        ids = {v for v in (data.get("previous"), data.get("replacement_id")) if v}
        ids.update(r["id"] for r in hints.get("references", []))
        if ids:
            allowed = set(visible(req).filter(pk__in=ids).values_list("pk", flat=True))
            for key in ("previous", "replacement_id"):
                if data.get(key) not in allowed:
                    data[key] = None
            if hints:
                filtered = [v for v in hints.get("references", []) if v["id"] in allowed]
                objective = {**goal, "learning": {**hints, "references": filtered}}
                if goal.get("history"):
                    objective["history"] = {
                        **goal["history"],
                        "examples": [v["number"] for v in filtered],
                    }
                data["brief"] = {**data["brief"], "objective": objective}
        return data

    class Meta(BriefSummary.Meta):
        exclude = ("workspace", "signature")


class Briefs(ReadRecords):
    queryset = Brief.objects.select_related(
        "actor__user", "quote", "task", "replacement", "selected_by__user", "enquiry", "shipment"
    )
    serializer_class = BriefDetail
    write_roles = STAFF
    action_roles = {
        "prebill": FINANCE,
        "preparation": FINANCE,
        "withdraw": STAFF,
        "assess": LEADS,
        "reuse": SALES,
        "price": SALES,
    }
    search_fields = (
        "number",
        "title",
        "quote__number",
        "shipment__number",
        "enquiry__number",
        "task__number",
        "bill__number",
        "run__number",
        "payout__number",
        "collection__number",
    )
    filters = {
        "state": "state",
        "kind": "kind",
        "shipment": "shipment_id",
        "enquiry": "enquiry_id",
        "bill": "bill_id",
        "run": "run_id",
        "customer": "customer_id",
    }

    def get_queryset(self):
        return super().get_queryset().filter(pk__in=visible(self.request).values("pk"))

    def get_serializer_class(self):
        return BriefSummary if self.action == "list" else BriefDetail

    def create(self, request):
        plan = propose(request)
        return Response(self.get_serializer(plan).data, status=201)

    @action(detail=False, methods=["post"])
    def prebill(self, request):
        from .prebill.analysis import propose

        return Response(self.get_serializer(propose(request)).data, status=201)

    @action(detail=True, methods=["post"])
    def preparation(self, request, pk=None):
        from .prebill.service import preview

        return Response(preview(request, self.get_object()))

    @action(detail=False, methods=["get"])
    @consistent_read
    def related(self, request):
        from .related import linked

        return Response(linked(request))

    @action(detail=True, methods=["get"])
    @consistent_read
    def results(self, request, pk=None):
        from .results import report

        return Response(report(request, self.get_object()))

    @action(detail=True, methods=["get"])
    @consistent_read
    def changes(self, request, pk=None):
        from .impact import live_check

        return Response(live_check(request, self.get_object())[0])

    @action(detail=True, methods=["post"])
    def follow(self, request, pk=None):
        from .impact import follow

        new = follow(request, self.get_object())
        return Response(self.get_serializer(new).data, status=201)

    @action(detail=True, methods=["post"])
    def assess(self, request, pk=None):
        from .results import assess

        return Response(assess(request, self.get_object()))

    @action(detail=True, methods=["post"])
    def refer(self, request, pk=None):
        p = self.get_object()
        referrals.route(request, p)
        return self.saved(p)

    @action(detail=True, methods=["post"])
    def release(self, request, pk=None):
        p = self.get_object()
        referrals.release(request, p)
        return Response(dict(version=p.version))

    @action(detail=True, methods=["post"])
    def price(self, request, pk=None):
        p = self.get_object()
        return Response(self.get_serializer(referrals.price(request, p)).data, status=201)

    @action(detail=True, methods=["post"])
    def execute(self, request, pk=None):
        plan = self.get_object()
        execute(
            request,
            plan,
            text_input(request, "choice", 80),
            text_input(request, "reason", 600, required=False),
        )
        return self.saved(plan)

    @action(detail=True, methods=["post"])
    def replan(self, request, pk=None):
        plan = self.get_object()
        if plan.state != "review":
            raise ValidationError("只能修订待确认方案。")
        if plan.kind in ("bill", "prebill") or request.data.get("bill"):
            raise ValidationError("请在账单方案中按最新依据重算。")
        referrals.authorize(request, plan, "revise")
        new = propose(request, plan)
        return Response(self.get_serializer(new).data, status=201)

    @action(detail=True, methods=["post"])
    def decline(self, request, pk=None):
        plan = self.get_object()
        if plan.state != "review":
            raise ValidationError("这条建议已处理。")
        assigned = referrals.authorize(request, plan, "review")
        reason = text_input(request, "reason", 600)
        referrals.close(request, plan, assigned, "declined", reason)
        revise(
            plan,
            state="declined",
            rationale=reason,
            selected_by=request.member,
            selected_at=timezone.now(),
        )
        record_event(request, plan, "decline", reason=reason)
        return self.saved(plan)

    @action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        plan = self.get_object()
        withdraw(request, plan, text_input(request, "reason"))
        return self.saved(plan)

    @action(detail=True, methods=["post"])
    def reuse(self, request, pk=None):
        plan = self.get_object()
        if plan.state != "done" or not plan.quote_id or not plan.inputs.get("strategy"):
            raise ValidationError("仅能调整明确选择过策略的已执行报价案例。")
        flag = request.data.get("allow")
        if not isinstance(flag, bool) or flag == plan.reuse_preference:
            raise ValidationError("请选择需要变更的引用状态。")
        note = text_input(request, "reason", 600)
        revise(plan, reuse_preference=flag)
        record_event(request, plan, "preference", allow=flag, reason=note)
        return self.saved(plan)

    @action(detail=True, methods=["post"])
    def feedback(self, request, pk=None):
        plan = self.get_object()
        if plan.state != "done" or plan.outcome:
            raise ValidationError("仅可对已执行的建议评价一次。")
        helpful = serializers.ChoiceField(choices=["useful", "change"]).run_validation(
            request.data.get("outcome")
        )
        note = text_input(request, "feedback", 600, required=helpful == "change")
        revise(
            plan,
            outcome=helpful,
            feedback=note,
            settled_at=timezone.now(),
            settled_by=request.member,
        )
        record_event(request, plan, "feedback", outcome=helpful, feedback=note)
        return self.saved(plan)


class ReadInstruction(Scoped, APIView):
    """Explicitly opted-in structured extraction, outside the company mutation lock."""

    readonly_post = True
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"

    def post(self, request):
        require(request, DESK)
        if request.data.get("use_model") is not True or not (
            request.workspace.ai_enabled and settings.OPENAI_API_KEY
        ):
            raise PermissionDenied("须启用模型并明确同意本次解析。")
        inputs = validate_payload(request.data)
        if inputs.get("bill"):
            raise ValidationError("账单研判直接核对本地账务依据。")
        source = resolve_subject(request, inputs)
        if isinstance(source, Shipment):
            raise ValidationError("在单票作业中请直接核实实际证据。")
        text = source_text(inputs, source)
        if len(text) > 12000:
            raise ValidationError("请将本次模型输入控制在 12000 字以内。")
        with invocation(
            request, source or request.workspace, "instruction", "inbox" if source else "pasted"
        ):
            result, checks = provider.request_review(text, MAIL_KEYS)
        with finish(request, external=True):
            proof = record_event(
                request,
                source or request.workspace,
                "brief_extract",
                model=settings.OPENAI_MODEL,
                input=source_digest(text),
                fields=result,
                checks=checks,
                schema=provider.REVISION,
                version=source.version if source else None,
            )
        return Response(
            {
                "reading": proof.pk,
                "provider": settings.OPENAI_MODEL,
                "fields": result,
                "checks": checks,
            }
        )


class Studio(Scoped, APIView):
    def get(self, request):
        plans = visible(request)
        pending = plans.filter(state="review")
        totals = plans.filter(state="done")
        activity = {
            "pending": pending.count(),
            "done": totals.count(),
            "useful": totals.filter(outcome="useful").count(),
            "changed": totals.filter(outcome="change").count(),
            "withdrawn": plans.filter(state="withdrawn").count(),
            "declined": plans.filter(state="declined").count(),
            "revised": plans.filter(state="superseded").count(),
            "won": totals.filter(quote__state="won").count(),
            "completed": totals.filter(task__completed_at__isnull=False).count(),
        }
        queue = []
        if request.member.role in STAFF:
            from itertools import islice

            from ..boards.related import pending as operational_tasks

            queue = list(islice(operational_tasks(request), 8))
            from ..agenda.operations import documents_and_dates
            from ..agenda.signals import Context, score

            cases = sorted(documents_and_dates(Context(request, timezone.localtime())), key=score)
            for value in cases:
                if value["kind"] in ("cutoff", "eta", "mismatch"):
                    queue.append(
                        {
                            "type": "shipment",
                            "id": value["id"],
                            "number": value["number"],
                            "label": value["customer"],
                            "kind": value["kind"],
                            "due": value.get("due"),
                        }
                    )
                if len(queue) >= 10:
                    break
        if request.member.role in DESK:
            messages = Enquiry.objects.filter(
                workspace=request.workspace, state__in=["new", "reviewed"]
            ).order_by("-id")
            queue += [
                {
                    "type": "source",
                    "id": obj.pk,
                    "number": obj.number,
                    "label": obj.subject,
                    "kind": "mail",
                }
                for obj in messages.only("number", "subject")[:10]
            ]
        return Response({"activity": activity, "queue": queue})
