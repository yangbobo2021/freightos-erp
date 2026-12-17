# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An opted-in, persistent turn. Existing one-shot callers can still ask privately."""

from django.core import signing
from rest_framework import serializers as s
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from ..access import Conflict, revise
from ..application.review import finish
from ..application.scopes import SALT, principal, token
from ..assistant import Assistant, ProviderError
from ..dialogue import references, schema, service
from ..explore.library import guard
from ..foundation import providers
from ..foundation.fingerprints import native
from ..intelligence import guide, targets, worklist
from ..intelligence.agent import briefing, intent, orchestrator, rfq_terms, runtime, tools
from ..intelligence.agent import context as facts
from ..models import Workspace
from ..questions.context import Question
from ..questions.router import shipment_codes
from .capabilities import directory
from .threads import identity
from .views import interpret, named, transform


class Preferences(s.Serializer):
    version = s.ChoiceField(choices=(1, 2))
    review_steps = s.BooleanField(default=False)
    order = s.ChoiceField(choices=facts.ORDERS, default="priority")
    share_counts = s.BooleanField(default=False)


class Conversation(s.Serializer):
    thread = s.UUIDField(required=False)
    scope = s.ChoiceField(choices=("global", "view", "record", "task"), required=False)
    view = s.DictField(required=False)
    label = s.CharField(required=False, max_length=1500)
    carry = s.BooleanField(default=True)
    fallback = s.BooleanField(default=False)
    agent = s.DictField(required=False)

    def validate_agent(self, value):
        if any(
            key in value and type(value[key]) is not bool
            for key in ("share_counts", "review_steps")
        ):
            raise ValidationError("请检查动作参数，存在未声明的字段。")
        return schema.valid(Preferences(), value)


def remember(request, answer):
    proof = answer.get("proof") or {}
    link = proof.get("context")
    memory = {}
    if link:
        try:
            payload = signing.loads(link, salt=SALT, max_age=3600)
        except signing.BadSignature:
            payload = None
        if payload and payload.get("actor") == principal(request):
            memory["scope"] = payload["scope"]
    shipment = proof.get("shipment") or (proof.get("plan") or {}).get("shipment")
    if not shipment and not proof:
        shipment = next(
            (r["id"] for r in references.references_in_answer(answer) if r["kind"] == "shipments"),
            None,
        )
    if isinstance(shipment, int):
        memory["shipment"] = shipment
    return native(memory)


def response(turn):
    return Response(
        {**turn.reply, "work": {**service.summary(turn.thread), "sequence": turn.sequence}}
    )


def prior(request, thread, view, carry):
    data = request.data
    if data.get("purpose", "answer") != "answer":
        return
    selected = view.get("selected", [])
    if (
        thread
        and carry
        and (
            thread.memory.get("scope", {}).get("schedule")
            or all(
                view.get(k) == thread.view.get(k)
                for k in ("kind", "selected", "filters", "definition")
            )
        )
    ):
        if scope := thread.memory.get("scope"):
            data["context"] = token(request, scope)
        if thread.memory.get("shipment") and not data.get("shipment") and not data.get("context"):
            data["shipment"] = thread.memory["shipment"]
    if (
        carry
        and len(selected) == 1
        and selected[0]["kind"] == "shipments"
        and not (data.get("context") or data.get("shipment"))
    ):
        data["shipment"] = selected[0]["id"]


class WorkAssistant(Assistant):
    def get(self, request):
        # Private preview. Opening the context panel never calls a model.
        thread = None
        params = request.query_params
        if "thread" in params or "version" in params:
            uid = s.UUIDField().run_validation(params.get("thread"))
            version = s.IntegerField(min_value=1).run_validation(params.get("version"))
            thread = service.load(request, uid)
            if thread.state != "active" or thread.version != version:
                raise Conflict()
        ctx = facts.Context(request, {}, {}, thread)
        data = ctx.public()
        if thread:
            ctx.check()
            data["plan"] = briefing.plan_label(ctx)
        return Response(data, headers={"Cache-Control": "private, no-store"})

    def post(self, request):
        if "work" not in request.data:
            return super().post(request)
        if request.data.get("purpose", "answer") not in (
            "answer",
            "track",
            "metric",
        ) or request.data.get("mode", "local") not in ("local", *providers.EXTERNAL):
            raise ValidationError("请从单证或录入页面办理此项业务。")
        key, signature = identity(request)
        if turn := service.previous(request, key, signature):
            return response(turn)
        work = schema.valid(Conversation(), request.data["work"])
        uid = work.get("thread")
        item = service.load(request, uid, writable=True) if uid else None
        if item and item.state != "active":
            raise Conflict()
        values = schema.checked({k: work[k] for k in ("scope", "view") if k in work}, item)
        view = values.get("view", item.view if item else {})
        words = work.get("label") or request.data.get("question") or request.data.get("value")
        words = s.CharField(max_length=1500).run_validation(words)
        guard(request, view)
        selected = schema.selected(view)
        watched = references.freeze(request, selected)
        request.conversational = True
        ctx = None
        question = request.data.get("question")
        topic = ""
        literal = []
        index = None
        if request.data.get("purpose", "answer") == "answer" and isinstance(question, str):
            native_model = bool(
                work.get("agent", {}).get("version") == 2 and providers.selected(request)
            )
            text = question.strip() if native_model else guide.normalize_question(question)
            if (
                item
                and work["carry"]
                and (not native_model or not (item.memory.get("agent") or {}).get("choices"))
                and (
                    choice := guide.select(
                        request, item.memory, text, request.data.get("lang") == "en"
                    )
                )
            ):
                text = choice
                work["carry"] = False
                request.data["work"]["carry"] = False
                request.data["mode"] = "local"
                request.data.pop("context", None)
                request.data.pop("shipment", None)
            request.data["question"] = text
            topic = "" if native_model else guide.kind(text)
            pasted = rfq_terms.INTAKE.fullmatch(text)
            if pasted:
                # The delimited text is source evidence, not a request for a remote read.
                request.data["mode"] = "local"
                work.setdefault("agent", {"version": 1})
            if not pasted and (phrase := targets.target(text)):
                index = targets.Index(request)
                # Saved titles stay local. Standard navigation remains model-led
                # whenever external planning is enabled.
                literal = index.literal(phrase, private_only=native_model)
                if literal:
                    topic = "named"
            if work.get("agent") and not literal:
                ctx = facts.Context(request, work, view, item)
                # A specific, previously opened worklist refinement stays local.
                agenda = (
                    item.memory.get("scope", {}).get("agenda") if item and work["carry"] else None
                )
                refinement = worklist.interpret(text, agenda) if agenda else None
                if refinement and refinement.choice and refinement.followup and not ctx.plan:
                    request.data["mode"] = "local"
                if native_model and providers.selected(request):
                    # No classifier has filtered the question or picked the evidence.
                    topic = "capabilities"
                    ctx.catalog = directory(request, ctx.en)
                    ctx.view_index = index or targets.Index(request)

                    def navigate(key):
                        return transform(
                            request, view, item.draft if item else {}, [{"op": "open", "view": key}]
                        )

                    ctx.navigate = navigate

                    def adjust(source, editable):
                        # Reuse only an independently bound, local View API operation.
                        original = request.data["question"]
                        request.data["question"] = source
                        try:
                            response = interpret(request, item, view, allow_external=False)
                            if not response:
                                return None
                            value = response.data
                            if value.get("interaction", {}).get("draft") and not editable:
                                return None
                            return value
                        finally:
                            request.data["question"] = original

                    ctx.adjust = adjust
                elif topic not in ("hello", "help", "identity", "thanks"):
                    ctx.intent = intent.identify(ctx, text)
                request.assistant_context = ctx
                if selected:

                    def check_selection(now):
                        if references.freeze(request, selected) != watched:
                            raise Conflict()

                    ctx.checks.append(check_selection)
                if ctx.intent:
                    if not pasted:
                        shipment_codes(text, ctx.en)
                    topic = "agent"
            # Only a complete read can take precedence over view filters.
            # Ambiguous text must still go through draft and action authorization.
            if not topic:
                prior_scope = (item.memory.get("scope") or {}) if item and work["carry"] else {}
                plan = worklist.interpret(text, prior_scope.get("agenda"))
                if plan and plan.choice:
                    topic = "agenda"
        # A complete structured query is local. Resolve an unknown field
        # with the narrow fields protocol before sending any free-form turn.
        if literal:
            interaction = named(request, item, view, literal)
        elif topic == "capabilities":
            interaction = interpret(request, item, view, query_only=True)
        else:
            interaction = None if topic else interpret(request, item, view)
        if interaction is None:
            prior(request, item, view, work["carry"])
        try:
            result = interaction if interaction is not None else self.answer(request, item, view)
        except ProviderError:
            if not work["fallback"] or not providers.selected(request):
                raise
            request.data["mode"] = "local"
            result = self.answer(request, item, view)
            result.data["degraded"] = True
        if result.status_code != 200:
            return result
        reply = native(result.data)
        if attempt := getattr(request, "model_attempt", None):
            reply["model_call"] = attempt
            if ctx:
                reply["model_calls"] = request.model_attempts
            if attempt.get("status") == "returned":
                reply["mode"] = attempt["provider"]
        memory = remember(request, reply)
        if guidance := reply.get("guidance"):
            if (
                item
                and work["carry"]
                and all(
                    view.get(k) == item.view.get(k)
                    for k in ("kind", "selected", "filters", "definition")
                )
            ):
                memory = dict(item.memory)
            memory["menu"] = [option["key"] for option in guidance["options"]]
        if ctx and (trace := reply.get("agent")):
            if ctx.carry and item and trace["tool"] in tools.BASIC and not memory:
                memory = dict(item.memory)
            memory["agent"] = ctx.remember(trace["tool"])
        adjusted = reply.get("interaction")
        if adjusted:
            values["view"] = adjusted["view"]
            if values.get("scope", item.scope if item else None) == "record" and not adjusted[
                "view"
            ].get("selected"):
                values["scope"] = "view"
            if "draft" in adjusted:
                values["draft"] = adjusted["draft"]
        else:
            reply["level"] = 2 if reply.get("proof") or reply.get("offers") else 0
            if (
                ctx
                and ctx.catalog
                and not any(
                    r.get("reads") or any(c.get("record") for c in r["cards"])
                    for r in reply.get("agent", {}).get("goals", [])
                )
            ):
                reply["level"] = 0
        # Recheck the grant and observed business versions after a slow provider response.
        with finish(request):
            if turn := service.previous(request, key, signature):
                return response(turn)
            if not Workspace.objects.filter(
                pk=request.workspace.pk, version=request.workspace.version
            ).exists():
                raise PermissionDenied()
            thread = service.load(request, uid, writable=True) if uid else None
            guard(request, view)
            if ctx and reply.get("agent"):
                ctx.check()
            service.guard_reply(request, reply)
            seen = references.references_in_answer(reply)
            if memory.get("shipment"):
                seen.append({"kind": "shipments", "id": memory["shipment"]})
            if request.data.get("shipment"):
                seen.append({"kind": "shipments", "id": request.data["shipment"]})
            if adjusted:
                guard(request, values["view"])
                if references.freeze(request, selected) != watched:
                    raise Conflict()
                selected = schema.selected(values["view"])
            frames = references.include(request, selected, seen)
            if not adjusted and frames[: len(watched)] != watched:
                raise Conflict()
            if not thread:
                thread = service.open_thread(request, dict(title=words[:160], **values))
                thread.memory = memory
                thread.save(update_fields=["memory"])
            else:
                draft = dict(thread.draft)
                if request.data.get("purpose", "answer") == "answer":
                    draft.pop("question", None)
                if "draft" in values:
                    values["proposal"] = None
                values.setdefault("draft", draft)
                revise(thread, memory=memory, context_at=thread.version + 1, **values)
            turn = service.record(
                request,
                thread,
                "answer",
                frames,
                instruction=words,
                reply=reply,
                request_key=key,
                signature=signature,
            )
        return response(turn)

    def answer(self, request, thread, view):
        context = request.data.pop("work")
        try:
            ctx = getattr(request, "assistant_context", None)
            if ctx and (ctx.intent or ctx.catalog):
                q = Question(request, request.data["question"], ctx.en)
                answer = (
                    orchestrator.run(ctx, q)
                    if ctx.catalog
                    else runtime.run(ctx, q, remote=providers.selected(request))
                )
                if ctx.draft:
                    answer["interaction"] = transform(
                        request, view, thread.draft if thread else {}, [ctx.draft]
                    )
                return Response(answer)
            return super().post(request)
        finally:
            request.data["work"] = context
