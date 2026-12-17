# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Separate a durable, one-shot send claim from the external request and its outcome."""

import os
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID

import httpx
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

from ..access import LEADS, record_event, revise
from ..boards.base import Board
from ..boards.freight import ensure
from ..borders import decisions, handoff
from ..continuity.gate import require_active
from ..controls.registers import TEAM
from ..entries import impact
from ..facts.capture import host_write
from ..models import Membership, Workspace
from . import staging
from .models import CDSTransmission

ENDPOINTS = {
    "sandbox": "https://test-api.service.hmrc.gov.uk",
    "production": "https://api.service.hmrc.gov.uk",
}
REJECTED = {400, 401, 403, 404, 405, 406, 413, 415, 422}
TIMEOUT = timedelta(minutes=10)


@dataclass(frozen=True)
class Delivery:
    state: str
    status: int | None = None
    checksum: str = ""
    conversation: str = ""
    reason: str = ""


def conversation_id(raw):
    try:
        parsed = UUID(raw)
        if parsed.int:
            return str(parsed)
    except (ValueError, AttributeError, TypeError):
        pass
    return ""


def authorization(m, *, pull=False):
    ensure(
        os.getenv("PORTFOLD_CDS_WORKSPACE") == str(m.workspace_id)
        and os.getenv("PORTFOLD_CDS_ENVIRONMENT") == m.environment
        and os.getenv("PORTFOLD_CDS_FILER") == m.facts["declarant"],
        "请核实发送环境、公司和申报人的通道授权。",
    )
    ensure(m.environment == "sandbox" or settings.PRODUCTION, "仅允许在正式部署环境使用生产接口。")
    token = os.getenv("PORTFOLD_CDS_PULL_TOKEN" if pull else "PORTFOLD_CDS_ACCESS_TOKEN", "")
    ensure(
        token and token.isascii() and all(32 < ord(x) < 127 for x in token),
        "请由获权服务提供有效的委托访问凭证。",
    )
    return token


def send(m, token):
    headers = {
        "Accept": f"application/vnd.hmrc.{m.api_version}+xml",
        "Content-Type": "application/xml; charset=UTF-8",
        "Authorization": "Bearer " + token,
    }
    if os.getenv("PORTFOLD_CDS_CSP") == "1":
        headers["X-Submitter-Identifier"] = m.facts["declarant"]
    try:
        with httpx.Client(trust_env=False, timeout=45, follow_redirects=False) as client:
            response = client.post(
                ENDPOINTS[m.environment] + "/customs/declarations/",
                headers=headers,
                content=m.xml.encode("utf-8"),
            )
    except (httpx.HTTPError, ValueError, UnicodeError):
        return Delivery("uncertain", reason="Transport interrupted")
    code = response.status_code
    digest = sha256(response.content).hexdigest()
    conversation = conversation_id(response.headers.get("X-Conversation-ID"))
    if code == 202 and conversation:
        return Delivery("sent", code, digest, conversation)
    if code in REJECTED:
        return Delivery("failed", code, digest, reason=f"HTTP {code}")
    return Delivery("uncertain", code, digest, reason=f"HTTP {code} / verify receipt")


def locked(workspace, number, actor):
    require_active()
    ws = Workspace.objects.select_for_update().filter(pk=workspace).first()
    ensure(ws, "请核对公司。")
    member = (
        Membership.objects.filter(
            workspace=ws, user__username=actor, user__is_active=True, active=True, role__in=TEAM
        )
        .select_related("user")
        .first()
    )
    ensure(member, "该用户未获当前公司的报关权限。")
    m = (
        CDSTransmission.objects.filter(workspace=ws, number=number)
        .select_related(
            "filing__entry__shipment",
            "filing__profile",
            "filing__revision",
            "reviewer__user",
            "author__user",
        )
        .first()
    )
    ensure(m, "请核对本公司的报文编号。")
    return Board(SimpleNamespace(workspace=ws, member=member, user=member.user)), m


@transaction.atomic
def reserve(workspace, number, actor, environment, checksum, live):
    board, m = locked(workspace, number, actor)
    ensure(
        m.environment == environment and m.checksum == checksum and m.state == "approved",
        "请核实环境、报文校验值及获批状态。",
    )
    ensure(
        m.reviewer_id
        and m.reviewed_at
        and m.reviewer_id != m.author_id
        and m.reviewer.active
        and m.reviewer.role in LEADS
        and m.reviewer.user.is_active
        and m.author.active
        and m.author.user.is_active
        and m.author.role in TEAM,
        "请重新核实发送委托和审批人。",
    )
    staging.current(m)
    if not live:
        return m, None
    token = authorization(m)
    with host_write(board.req, "send_cds/reserve"):
        revise(m, started_at=timezone.now(), state="sending")
        record_event(board.req, m, "cds_sending", sha256=checksum, environment=m.environment)
        staging.tasks(board.req, m)
    return m, token


def acknowledge(board, m, conversation, proof):
    ensure(
        conversation
        and not CDSTransmission.objects.filter(
            workspace=board.ws, environment=m.environment, conversation=conversation
        )
        .exclude(pk=m.pk)
        .exists(),
        "请核实唯一有效的会话编号。",
    )
    f = m.filing
    ensure(f.state == "approved", "交接状态已变化，请核实外部申报。")
    try:
        handoff.verify(f)
    except APIException:
        impact.affected(board.req, [f.entry_id], m.number)
    decisions.receive(
        board,
        f,
        dict(
            kind="sent",
            at=m.started_at,
            message_id=conversation,
            code="202" if m.http_status == 202 else "",
            evidence=proof,
        ),
        channel="cds",
        source_digest=m.checksum,
        claimed=True,
    )
    return conversation


@transaction.atomic
def finish(workspace, number, actor, checksum, response):
    board, m = locked(workspace, number, actor)
    ensure(m.state == "sending" and m.checksum == checksum, "请人工核实本次传输。")
    with host_write(board.req, "send_cds/result"):
        state = response.state
        m.http_status = response.status
        reason = response.reason
        conversation = ""
        if state == "sent":
            try:
                with transaction.atomic():
                    conversation = acknowledge(
                        board, m, response.conversation, "CDS · 202 · " + response.conversation
                    )
            except (APIException, IntegrityError):
                state = "uncertain"
                reason = "Confirm external receipt · " + response.conversation
        revise(
            m,
            state=state,
            conversation=conversation,
            finished_at=timezone.now(),
            response_digest=response.checksum,
            reason=reason,
        )
        staging.tasks(board.req, m)
        record_event(
            board.req,
            m,
            "cds_result",
            result=state,
            http=m.http_status,
            conversation=conversation,
            sha256=m.response_digest,
        )
    return state


def available(m):
    return (
        m.state == "uncertain" or m.state == "sending" and m.started_at <= timezone.now() - TIMEOUT
    )


def reconcile(board, m, d):
    ensure(available(m), "请先等待本次传输完成。")
    received = d["outcome"] == "received"
    if received:
        conversation = acknowledge(board, m, conversation_id(d["conversation"]), d["evidence"])
    else:
        ensure(not d["conversation"], "渠道未收到时请勿登记会话号。")
        conversation = ""
    revise(
        m,
        state="sent" if received else "failed",
        conversation=conversation,
        resolution=d["evidence"],
        finished_at=m.finished_at or timezone.now(),
    )
    staging.tasks(board.req, m)
    record_event(
        board.req,
        m,
        "cds_reconcile",
        result=m.state,
        conversation=conversation,
        proof=d["evidence"],
    )
