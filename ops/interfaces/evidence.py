# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Version-by-version reconstruction without a path that overwrites business state."""

import io

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import Conflict, Scoped, positive_id
from ..application.chain import chain
from ..application.history import AUDITORS, audit_fields, originals, permitted, related
from ..dialogue import service as threads
from ..facts.history import delta, validate, versions
from ..facts.originals import read_bytes, unavailable
from ..facts.seals import event_seal, operation_seal, revision_seal
from ..models import Audit
from ..report_read import consistent_read

PAGE = 24


def check(row):
    if not validate(row):
        raise Conflict("历史依据校验失败，请联系主管核实。")
    return row


def describe(item):
    return dict(
        uid=item.uid,
        version=item.version,
        name=item.filename,
        sha256=item.sha256,
        size=item.size,
        mime=item.mime,
        received=item.created_at,
        archived=item.archived_at,
        held=bool(item.hold),
        storage=item.location.get("storage", "database"),
        disposed=item.disposed_at,
        retention_until=item.retention_until,
        locked_until=item.location.get("locked_until"),
    )


def describe_event(e, details):
    binding = getattr(e, "trail", None)
    op = binding.operation if binding else None
    if op and (
        operation_seal(op) != op.seal
        or op.workspace_id != e.workspace_id
        or not any(x["id"] == e.pk and x["hash"] == event_seal(e) for x in op.events)
    ):
        raise Conflict("历史依据校验失败，请联系主管核实。")
    return dict(
        id=e.pk,
        action=e.action,
        at=e.created_at,
        operation=op.uid if op else None,
        actor=op.username if op else e.user.username if e.user else None,
        changes=e.changes if details else None,
    )


def header(row):
    op = row.operation
    return dict(
        ordinal=row.ordinal,
        version=(row.after or {}).get("version"),
        actor=op.username,
        role=op.authority["role"],
        at=op.happened_at,
        operation=op.uid,
        seal=row.seal,
        verified=row.seal == revision_seal(row) and op.seal == operation_seal(op),
    )


def selected_record(source, row, compare, live, full):
    previous = row.before if not compare else compare.after
    before = source.project(previous)
    after = source.project(row.after)
    op = row.operation
    current = source.values(live)
    authorized = op.authority if full else {"role": op.authority["role"]}
    return dict(
        **header(row),
        before=before,
        after=after,
        changes=delta(before, after),
        changed_since=delta(after, current),
        against=compare.ordinal if compare else None,
        authority=authorized,
        origin=op.source if full else op.source.split(" ", 1)[0],
        context=op.context if full else {},
        reason=op.reasoning if full else "",
        previous=row.previous,
    )


class JobChain(Scoped, APIView):
    @consistent_read
    def get(self, request, pk):
        params = request.query_params
        page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
            params.get("page", 1)
        )
        return Response(
            chain(
                request,
                pk,
                page=page,
                section=params.get("section", ""),
                stamp=params.get("stamp", ""),
                focus=params.get("focus", ""),
                files=serializers.BooleanField().run_validation(params.get("files", False)),
            )
        )


class Timeline(Scoped, APIView):
    @consistent_read
    def get(self, request, kind, pk):
        source = permitted(request, kind)
        obj = source.get(pk)
        ws = request.workspace
        history = versions(ws, source.resource, pk)
        p = request.query_params
        integer = serializers.IntegerField(min_value=1, max_value=1000000)
        start = (integer.run_validation(p.get("page", 1)) - 1) * PAGE
        since = (integer.run_validation(p.get("events", 1)) - 1) * PAGE
        recent = list(history[start : start + PAGE + 1])
        view = (
            get_object_or_404(history, ordinal=positive_id(p["at"]))
            if "at" in p
            else history.first()
        )
        against = (
            get_object_or_404(history, ordinal=positive_id(p["compare"]))
            if "compare" in p
            else None
        )
        admins = request.member.role in AUDITORS
        selected = None
        continuity = "unknown"
        if view:
            selected = selected_record(
                source, check(view), check(against) if against else None, obj, admins
            )
            if view.ordinal == 1:
                continuity = (
                    "baseline"
                    if view.before or view.operation.context.get("baseline")
                    else "created"
                )
            else:
                prior = history.get(ordinal=view.ordinal - 1)
                check(prior)
                continuity = "continuous" if prior.after == view.before else "gap"
        events = (
            Audit.objects.filter(workspace=ws, resource=source.resource, target=pk)
            .exclude(action__in=("model_request", "model_result"))
            .select_related("user", "trail__operation")
            .order_by("-pk")
        )
        log = list(events[since : since + PAGE + 1])
        return Response(
            dict(
                kind=kind,
                id=pk,
                workspace=ws.pk,
                current=source.values(obj),
                selected=selected,
                continuity=continuity,
                versions=[header(row) for row in recent[:PAGE]],
                more=len(recent) > PAGE,
                events=[describe_event(e, audit_fields(request, source, e)) for e in log[:PAGE]],
                more_events=len(log) > PAGE,
                originals=[
                    describe(o)
                    for o in originals(request, source, pk).defer("payload").order_by("-pk")
                ],
                related=related(request, source, obj),
                threads=[threads.summary(t) for t in threads.find(request, kind, pk)[:20]],
            )
        )


class Download(Scoped, APIView):
    @consistent_read
    def get(self, request, kind, pk, uid):
        source = permitted(request, kind)
        source.get(pk)
        item = get_object_or_404(originals(request, source, pk), uid=uid)
        history = versions(request.workspace, source.resource, pk)
        for row in history.iterator(chunk_size=20):
            found = any(
                (image or {}).get(item.slot)
                == dict(original=str(uid), size=item.size, sha256=item.sha256)
                for image in (row.before, row.after)
            )
            if found:
                check(row)
                break
        else:
            raise unavailable()
        response = FileResponse(
            io.BytesIO(read_bytes(item)),
            as_attachment=True,
            filename=item.filename,
            content_type="application/octet-stream",
        )
        response["X-Content-SHA256"] = item.sha256
        response["Cache-Control"] = "private, no-store"
        return response
