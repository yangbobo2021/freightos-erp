# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Confirm the same operation that was previewed, under the current office lock."""

from datetime import UTC, timedelta
from uuid import uuid4

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..access import Conflict, record_event, revise
from ..facts.capture import recording
from ..foundation.fingerprints import digest, native
from ..foundation.tracking import active_write
from .impact import projection
from .models import ActionProposal


def input_for(plan):
    return dict(
        channel=plan.channel,
        action=plan.action,
        target=plan.target,
        version=plan.target_version,
        arguments=plan.arguments,
        purpose=plan.purpose,
        context=plan.context,
    )


def fingerprint(plan):
    return digest(
        [
            str(plan.uid),
            str(plan.request_key),
            plan.workspace_id,
            plan.office_version,
            plan.owner_id,
            plan.grant_version,
            plan.role,
            input_for(plan),
            plan.preview,
            plan.basis,
            plan.expires_at.astimezone(UTC),
        ]
    )


def verify(req, plan):
    if (
        plan.owner_id != req.member.pk
        or plan.workspace_id != req.workspace.pk
        or (plan.role, plan.grant_version) != (req.member.role, req.member.version)
    ):
        raise PermissionDenied()
    if fingerprint(plan) != plan.fingerprint:
        raise Conflict("操作记录已变化，请重新核对预览。")
    return plan


def load(req, uid):
    return verify(
        req, get_object_or_404(ActionProposal, workspace=req.workspace, owner=req.member, uid=uid)
    )


def describe(plan):
    return dict(
        uid=plan.uid,
        fingerprint=plan.fingerprint,
        status=plan.status,
        expires_at=plan.expires_at,
        created_at=plan.created_at,
        executed_at=plan.executed_at,
        request_key=plan.request_key,
        impact=plan.preview,
        operation=plan.operation,
        result=plan.result,
        **input_for(plan),
    )


def simulate(req, command, target, version, arguments, invoke):
    # Use the same domain code, number checks and database constraints. No evidence,
    # business row, office sequence increment or on_commit hook can escape the savepoint.
    with transaction.atomic(), recording() as journal:
        result = invoke(req, command, target, version, arguments)
        outcome = projection(req, journal, command, result)
        transaction.set_rollback(True)
    return outcome


def propose(req, command, values, invoke, *, context=None, key=None):
    key = key or uuid4()
    packet = dict(**values, context=context or {})
    if prior := ActionProposal.objects.filter(
        workspace=req.workspace, owner=req.member, request_key=key
    ).first():
        verify(req, prior)
        if digest(packet) != digest(input_for(prior)):
            raise Conflict("同一请求标识已有其他操作。")
        return prior
    target = values["target"]
    version = values["version"]
    preview, basis = simulate(req, command, target, version, values["arguments"], invoke)
    plan = ActionProposal(
        workspace=req.workspace,
        owner=req.member,
        role=req.member.role,
        grant_version=req.member.version,
        office_version=req.workspace.version,
        request_key=key,
        action=command.code,
        channel=values["channel"],
        target=target,
        target_version=version,
        arguments=values["arguments"],
        purpose=values["purpose"],
        context=context or {},
        preview=preview,
        basis=basis,
        expires_at=timezone.now() + timedelta(hours=24),
    )
    plan.fingerprint = fingerprint(plan)
    plan.save()
    record_event(
        req,
        plan,
        "action_preview",
        command.code,
        preview=plan.uid,
        fingerprint=plan.fingerprint,
        channel=plan.channel,
    )
    return plan


def withdraw(req, plan, reason):
    verify(req, plan)
    if plan.status != "proposed":
        raise Conflict()
    revise(plan, status="cancelled")
    record_event(req, plan, "action_withdraw", plan.action, reason=reason, preview=plan.uid)


def execute(req, plan, command, confirm, invoke):
    verify(req, plan)
    if command.code != plan.action or confirm != plan.fingerprint:
        raise ValidationError("请确认当前预览内容后再办理。")
    if plan.status == "executed":
        return plan
    if (
        plan.status != "proposed"
        or plan.expires_at <= timezone.now()
        or req.workspace.version != plan.office_version
    ):
        raise Conflict("操作记录已变化，请重新核对预览。")
    journal = active_write.get()
    if not journal or not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Action requires the workspace write lock.")
    journal.context = {
        **plan.context,
        "proposal": str(plan.uid),
        "action": command.code,
        "channel": plan.channel,
        "confirmed": plan.fingerprint,
    }
    journal.reason = plan.purpose
    outcome = invoke(req, command, plan.target, plan.target_version, plan.arguments)
    _, basis = projection(req, journal, command, outcome)
    if basis != plan.basis:
        raise Conflict("相关业务或办理影响已变化，请重新预览。")
    revise(
        plan,
        status="executed",
        executed_at=timezone.now(),
        result=native(outcome),
        operation=journal.uid,
    )
    record_event(
        req,
        plan,
        "action_execute",
        command.code,
        preview=plan.uid,
        operation=journal.uid,
        reason=plan.purpose,
        fingerprint=plan.fingerprint,
        channel=plan.channel,
    )
    return plan
