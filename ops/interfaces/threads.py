# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Task checkpoints, handoff and explicit preparation. Confirmation stays in actions."""

from rest_framework import serializers as s
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import STAFF, Conflict, Scoped, positive_id, require, revise
from ..actions import service as actions
from ..dialogue import references, schema, service
from ..dialogue.models import WorkReference
from ..foundation.fingerprints import digest
from ..report_read import consistent_read
from ..semantics.catalogue import INTERNAL
from . import commands
from .actions import parse


def identity(req):
    raw = req.headers.get("Idempotency-Key")
    key = s.UUIDField().run_validation(raw) if raw is not None else None
    return key, digest([req.path, req.headers.get("If-Match", ""), req.data])


def receipt(req, key, signature):
    if prior := service.previous(req, key, signature):
        return service.restored(req, prior.thread)


class ThreadWrite(Scoped, APIView):
    write_roles = INTERNAL
    # Replays must recheck the holder, membership, selected objects and visibility.
    use_receipts = False


class Threads(ThreadWrite):
    @consistent_read
    def get(self, request):
        p = request.query_params
        queryset = service.accessible(request).order_by("-updated_at", "-pk")
        if "kind" in p or "target" in p:
            queryset = service.find(request, p.get("kind", ""), positive_id(p.get("target")))
        if state := p.get("state"):
            queryset = queryset.filter(state=state)
        if q := p.get("q"):
            queryset = queryset.filter(title__icontains=q[:160])
        page = s.IntegerField(min_value=1, max_value=1000000).run_validation(p.get("page", 1))
        rows = list(queryset[(page - 1) * 30 : page * 30 + 1])
        return Response(dict(results=[service.summary(t) for t in rows[:30]], more=len(rows) > 30))

    def post(self, request):
        key, sig = identity(request)
        if prior := receipt(request, key, sig):
            return Response(prior, status=201)
        thread = service.open_thread(request, request.data)
        frames = references.freeze(request, schema.selected(thread.view))
        service.record(request, thread, "opened", frames, request_key=key, signature=sig)
        return Response(service.restored(request, thread), status=201)


class Thread(ThreadWrite):
    @consistent_read
    def get(self, request, uid):
        thread = service.load(request, uid)
        before = request.query_params.get("before")
        return Response(service.restored(request, thread, positive_id(before) if before else None))

    def patch(self, request, uid):
        key, sig = identity(request)
        if prior := receipt(request, key, sig):
            return Response(prior)
        thread = service.load(request, uid, writable=True)
        service.amend(request, thread, request.data, request_key=key, signature=sig)
        return Response(service.restored(request, thread))


class Transfer(ThreadWrite):
    write_roles = STAFF

    def post(self, request, uid):
        thread = service.load(request, uid, writable=True)
        return Response(service.handoff(request, thread, request.data))


def linked(command, target):
    if target and command.kind == "rfqs":
        return [dict(kind="inbox", id=target)]
    if target and (
        command.kind in references.EXTRAS
        or command.kind in references.SUBJECTS
        or command.kind in references.BOARDS
        or command.kind == "rates"
    ):
        return [{"kind": command.kind, "id": target}]
    return []


def proof_hash(frames):
    # A newly selected row on another screen cannot replace the original evidence.
    stable = [
        {**row, "originals": sorted(row["originals"], key=lambda v: v["uid"])}
        for row in sorted(frames, key=lambda v: (v["kind"], v["target"]))
    ]
    return digest(stable)


def changed(request, thread, plan):
    if not thread or plan.status != "proposed":
        return False
    rows = WorkReference.objects.filter(
        workspace=request.workspace,
        turn__thread=thread,
        turn__sequence=plan.context["turn"],
        turn__kind="preview",
        turn__proposal=plan.uid,
    ).values_list("kind", "target")
    refs = [dict(kind=kind, id=target) for kind, target in rows]
    return proof_hash(references.freeze(request, refs)) != plan.context.get("observations")


class Prepare(ThreadWrite):
    write_roles = STAFF

    def post(self, request, uid):
        key, sig = identity(request)
        if existing := service.previous(request, key, sig):
            proposal = actions.load(request, existing.proposal)
            return Response(
                dict(work=service.summary(existing.thread), proposal=actions.describe(proposal)),
                status=201,
            )
        thread = service.load(request, uid, writable=True)
        if thread.state != "active":
            raise Conflict()
        values = parse(request.data)
        command = commands.lookup(request, values["action"])
        refs = schema.selected(thread.view) + linked(command, values["target"])
        if command.code == "tasks.create" and (job := values["arguments"].get("shipment")):
            refs.append(dict(kind="shipments", id=positive_id(job)))
        frames = references.freeze(request, refs)
        proposal = actions.propose(
            request,
            command,
            values,
            commands.run,
            context=dict(
                thread=str(thread.uid), turn=thread.version + 1, observations=proof_hash(frames)
            ),
            key=key,
        )
        draft = {**thread.draft, **{k: v for k, v in values.items() if k != "channel"}}
        revise(thread, draft=draft, proposal=proposal.uid, context_at=thread.version + 1)
        service.record(
            request,
            thread,
            "preview",
            frames,
            proposal=proposal.uid,
            request_key=key,
            signature=sig,
            reply={"impact": proposal.preview},
        )
        return Response(
            dict(work=service.summary(thread), proposal=actions.describe(proposal)), status=201
        )


def for_plan(request, plan):
    uid = plan.context.get("thread")
    if not uid:
        return None
    require(request, STAFF)
    thread = service.load(request, uid)
    if plan.status == "proposed" and (thread.proposal != plan.uid or thread.state != "active"):
        raise Conflict("任务草稿或经办人已变化，请重新预览。")
    if thread.floor > plan.context["turn"]:
        raise PermissionDenied()
    return thread


def completed(request, thread, plan, command):
    refs = schema.selected(thread.view) + linked(command, plan.target)
    if plan.status == "executed" and isinstance(plan.result, dict):
        target = plan.result.get("id")
        if target:
            kind = (
                plan.result.get("slug")
                if command.board
                else (
                    "shipments"
                    if command.code == "quotes.accept"
                    else "bills"
                    if command.code == "payables.submit"
                    and plan.result.get("link", "").startswith("/bills/")
                    else command.kind
                )
            )
            if (
                kind in references.SUBJECTS
                or kind in references.EXTRAS
                or kind in references.BOARDS
                or kind == "rates"
            ):
                refs.append({"kind": kind, "id": positive_id(target)})
    frames = references.freeze(request, refs)
    fields = dict(proposal=None, context_at=thread.version + 1)
    if plan.status == "executed":
        fields.update(
            step=min(thread.step + 1, len(thread.steps)),
            draft={k: v for k, v in thread.draft.items() if k in ("note", "question")},
        )
    revise(thread, **fields)
    service.record(
        request,
        thread,
        plan.status,
        frames,
        proposal=plan.uid,
        reply=dict(action=plan.action, operation=plan.operation, status=plan.status),
    )
