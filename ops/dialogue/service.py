# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One current assignee per task. Each handoff establishes a fresh history boundary."""

from types import SimpleNamespace

from django.db.models import F
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import (
    COMMERCIAL,
    STAFF,
    Conflict,
    check_version,
    positive_id,
    record_event,
    require,
    revise,
)
from ..explore import library
from ..foundation.fingerprints import digest, native
from ..foundation.models import Membership
from ..foundation.tracking import active_write
from ..interaction import opening
from ..semantics.catalogue import INTERNAL
from . import references, schema
from .models import WorkReference, WorkThread, WorkTurn


def accessible(req):
    return WorkThread.objects.filter(
        workspace=req.workspace, owner=req.member, role=req.member.role, grant=req.member.version
    )


def load(req, uid, *, writable=False):
    item = get_object_or_404(accessible(req), uid=uid)
    if writable:
        check_version(req, item)
    return item


def summary(thread):
    return dict(
        uid=str(thread.uid),
        version=thread.version,
        scope=thread.scope,
        title=thread.title,
        owner=thread.owner_id,
        state=thread.state,
        updated_at=thread.updated_at,
        step=thread.step,
        count=len(thread.steps),
    )


def state(thread):
    return dict(
        view=thread.view,
        draft=thread.draft,
        steps=thread.steps,
        step=thread.step,
        proposal=str(thread.proposal) if thread.proposal else None,
    )


def find(req, kind, target):
    references.source(req, kind).get(target)
    return (
        accessible(req)
        .filter(
            turns__references__workspace=req.workspace,
            turns__references__kind=kind,
            turns__references__target=target,
            turns__sequence__gte=F("floor"),
        )
        .distinct()
        .order_by("-updated_at")
    )


def report_key(reply):
    proof = (reply or {}).get("proof") or {}
    scope = (proof.get("report") or {}).get("scope") or proof.get("preset") or {}
    return scope.get("concept") if isinstance(scope, dict) else None


def destinations(reply):
    reply = reply or {}
    primary = (reply.get("interaction") or {}).get("view")
    if primary and primary.get("destination"):
        yield primary
    for goal in (reply.get("agent") or {}).get("goals", []):
        for option in goal.get("destinations", []):
            yield option["view"]
        if view := goal.get("navigation"):
            if view.get("destination") and view != primary:
                yield view


def guard_reply(req, reply):
    for view in destinations(reply):
        opening.guard(req, view)
    for supplement in ((reply or {}).get("proof") or {}).get("additional", []):
        guard_reply(req, dict(proof=supplement))
    if value := report_key(reply):
        from ..explore.publication import guard_report

        guard_report(req, value)


def previous(req, request_key, signature):
    if not request_key:
        return None
    turn = (
        WorkTurn.objects.filter(workspace=req.workspace, actor=req.member, request_key=request_key)
        .select_related("thread")
        .first()
    )
    if not turn:
        return None
    if turn.input_hash != signature:
        raise Conflict("同一请求标识已有其他操作。")
    thread = load(req, turn.thread.uid)
    if turn.sequence < thread.floor:
        raise PermissionDenied()
    references.grouped(req, [{"kind": r.kind, "id": r.target} for r in turn.references.all()])
    library.guard(req, turn.snapshot.get("view"))
    opening.guard(req, turn.snapshot.get("view"))
    guard_reply(req, turn.reply)
    return turn


def record(
    req,
    thread,
    kind,
    frames,
    *,
    instruction="",
    reply=None,
    proposal=None,
    request_key=None,
    signature="",
):
    writer = active_write.get()
    if writer:
        writer.context.update(thread=str(thread.uid), turn=thread.version)
    turn = WorkTurn.objects.create(
        workspace=req.workspace,
        thread=thread,
        sequence=thread.version,
        actor=req.member,
        role=req.member.role,
        grant=req.member.version,
        kind=kind,
        instruction=instruction,
        reply=native(reply or {}),
        snapshot=state(thread),
        proposal=proposal,
        operation=writer.uid if writer else None,
        request_key=request_key,
        input_hash=signature,
    )
    references.store(turn, frames)
    record_event(
        req,
        thread,
        "thread_" + kind,
        str(thread.uid),
        turn=turn.sequence,
        proposal=proposal,
        owner=thread.owner_id,
        references=len(frames),
        content=digest([turn.instruction, turn.reply, turn.snapshot]),
    )
    return turn


def open_thread(req, values):
    data = schema.checked(values)
    data.setdefault("scope", "global")
    data.setdefault("title", "")
    return WorkThread.objects.create(
        workspace=req.workspace,
        owner=req.member,
        role=req.member.role,
        grant=req.member.version,
        **data,
    )


def amend(req, thread, values, *, kind="edit", request_key=None, signature=""):
    data = schema.checked(values, thread)
    if "draft" in data and any(
        data["draft"].get(key) != thread.draft.get(key)
        for key in ("action", "target", "version", "arguments", "purpose")
    ):
        data["proposal"] = None
    if data.get("state") == "done":
        data["proposal"] = None
    if "view" in data and data["view"] != thread.view:
        # A personal schedule is independent of the page opened to inspect a source.
        # Never carry record selection, proposals or a report into a different view.
        memory = thread.memory
        if memory.get("scope", {}).get("schedule"):
            data["memory"] = {key: memory[key] for key in ("scope", "agent") if key in memory}
        elif any(k in (memory.get("agent") or {}) for k in ("terms", "choices")):
            # Keep ordered public references and a snapshot for change detection only.
            # They never select a new record or grant permission.
            data["memory"] = {
                "agent": {
                    k: v
                    for k, v in memory["agent"].items()
                    if k in ("terms", "choices", "choice_target")
                }
            }
        else:
            data["memory"] = {}
    if not data:
        raise ValidationError("请指定要更新的任务内容。")
    frames = references.freeze(req, schema.selected(data.get("view", thread.view)))
    revise(thread, **data, context_at=thread.version + 1)
    return record(req, thread, kind, frames, request_key=request_key, signature=signature)


def handoff(req, thread, data):
    require(req, STAFF)
    schema.check_keys(data, ("recipient", "note", "selected", "role", "version"))
    member = get_object_or_404(
        Membership.objects.select_related("user"),
        workspace=req.workspace,
        pk=positive_id(data.get("recipient")),
        active=True,
        user__is_active=True,
        role__in=INTERNAL,
    )
    if member.pk == req.member.pk or member.role not in STAFF or thread.state != "active":
        raise ValidationError("请选择仍可接手的本机构在岗人员。")
    if member.role != data.get("role") or member.version != data.get("version"):
        raise Conflict()
    note = serializers.CharField(max_length=600).run_validation(data.get("note"))
    refs = references.normalize(data.get("selected", []))
    allowed = set(
        WorkReference.objects.filter(
            workspace=req.workspace, turn__thread=thread, turn__sequence__gte=thread.floor
        ).values_list("kind", "target")
    )
    if any((r["kind"], r["id"]) not in allowed for r in refs):
        raise PermissionDenied()
    references.grouped(req, refs)
    recipient = SimpleNamespace(
        user=member.user,
        member=member,
        workspace=req.workspace,
        commercial=member.role in COMMERCIAL,
        query_params={},
    )
    frames = references.freeze(recipient, refs)
    # The new holder sees the handoff note and only the selected, re-read references.
    # Authorizations, free-form conversation, filters and monetary drafts stay behind.
    revise(
        thread,
        owner=member,
        role=member.role,
        grant=member.version,
        scope="task",
        title=note[:160],
        memory={},
        view={"selected": [references.pointer(f) for f in frames]},
        draft={},
        steps=[],
        step=0,
        proposal=None,
        floor=thread.version + 1,
        context_at=thread.version + 1,
    )
    record(req, thread, "handoff", frames, instruction=note)
    return dict(transferred=True, uid=thread.uid, owner=member.pk, version=thread.version)


def restored(req, thread, before=None):
    log = thread.turns.filter(workspace=req.workspace, sequence__gte=thread.floor)
    if before is not None:
        log = log.filter(sequence__lt=before)
    page = list(
        log.select_related("actor__user").prefetch_related("references").order_by("-sequence")[:21]
    )
    context = list(
        WorkReference.objects.filter(
            workspace=req.workspace, turn__thread=thread, turn__sequence=thread.context_at
        )
    )
    refs = [r for item in page[:20] for r in item.references.all()]
    live = references.current(req, refs + context)

    def visible(items):
        return all((v.kind, v.target) in live for v in items)

    checks = {}

    def permitted_view(view, reply=None):
        term = report_key(reply)
        openings = list(destinations(reply))
        if (
            not term
            and not openings
            and not (view or {}).get("destination")
            and (not view or not (view.get("library") or view.get("definition", {}).get("concept")))
        ):
            return True
        key = digest([view, term, openings])
        if key not in checks:
            try:
                opening.guard(req, view)
                library.guard(req, view)
                guard_reply(req, reply)
                checks[key] = True
            except library.HIDDEN:
                checks[key] = False
        return checks[key]

    turns = []
    for item in reversed(page[:20]):
        frames = list(item.references.all())
        entry = dict(sequence=item.sequence, kind=item.kind, at=item.created_at)
        if visible(frames) and permitted_view(item.snapshot.get("view"), item.reply):
            entry.update(
                instruction=item.instruction,
                answer=item.reply,
                actor=item.actor.user.username,
                role=item.role,
                operation=item.operation,
                proposal=item.proposal,
                snapshot=item.snapshot,
                references=[references.presented(v, live) for v in frames],
            )
        else:
            entry.update(restricted=True)
        turns.append(entry)
    if not visible(context):
        raise PermissionDenied()
    active = state(thread)
    if not permitted_view(thread.view):
        active["view"] = {"route": "/explore"}
        active["draft"] = {}
        active["proposal"] = None
        active["view_restricted"] = True
    return dict(
        **{**summary(thread), **active},
        turns=turns,
        more=len(page) > 20,
        references=[references.presented(v, live) for v in context],
    )
