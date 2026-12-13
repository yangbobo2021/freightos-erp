# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Staff choose a named recipient after checking the exact customer projection."""

from django.shortcuts import get_object_or_404
from django.utils import timezone

from ..access import FINANCE, Conflict, next_number, positive_id, record_event, require, revise
from ..records import text_input
from ..sales.presentation import checksum
from .destinations import label, named
from .models import ClientAccess


def choices(req, company):
    require(req, FINANCE)
    if company is None:
        return ClientAccess.objects.none()
    return named(
        ClientAccess.objects.filter(workspace=req.workspace), req, company, rights=("billing",)
    ).order_by("contact", "pk")


def history(source):
    return [
        dict(
            id=x.pk,
            number=x.number,
            contact=label(x.portal),
            actor=x.actor.user.username,
            at=x.created_at,
            received=x.received_at,
            digest=x.digest,
            hidden=x.hidden_at,
            reason=x.reason,
            hidden_by=x.hidden_by.user.username if x.hidden_by_id else "",
            version=x.version,
        )
        for x in source.deliveries.select_related(
            "actor__user", "portal", "hidden_by__user"
        ).order_by("-pk")
    ]


def preview(req, source, company, body):
    contacts = choices(req, company).exclude(
        pk__in=source.deliveries.filter(hidden_at=None).values("portal_id")
    )
    return dict(
        contacts=[dict(id=x.pk, version=x.version, label=label(x)) for x in contacts],
        history=history(source),
        digest=checksum(body),
        original=body,
        version=source.version,
    )


def create(req, source, company, body, prefix, **fields):
    recipient = get_object_or_404(choices(req, company), pk=positive_id(req.data.get("contact")))
    digest = checksum(body)
    if (
        not body
        or recipient.version != positive_id(req.data.get("contact_version"))
        or req.data.get("digest") != digest
    ):
        raise Conflict("原文或接收人授权已变化，请再次核对。")
    if source.deliveries.filter(portal=recipient, hidden_at=None).exists():
        raise Conflict("该接收人已经可以查阅本单。")
    item = source.deliveries.create(
        workspace=req.workspace,
        number=next_number(req.workspace, prefix),
        portal=recipient,
        actor=req.member,
        original=body,
        digest=digest,
        **fields,
    )
    revise(source)
    record_event(
        req,
        source,
        "portal_publish",
        delivery=item.number,
        access=recipient.number,
        contact=label(recipient),
        digest=digest,
        **fields,
    )
    return item


def hide(req, source):
    require(req, FINANCE)
    item = get_object_or_404(
        source.deliveries,
        pk=positive_id(req.data.get("delivery")),
        workspace=req.workspace,
        hidden_at=None,
    )
    if item.version != positive_id(req.data.get("delivery_version")):
        raise Conflict()
    revise(item, hidden_at=timezone.now(), hidden_by=req.member, reason=text_input(req, "reason"))
    revise(source)
    record_event(
        req,
        source,
        "portal_hide",
        delivery=item.number,
        access=item.portal.number,
        reason=item.reason,
        received=item.received_at,
    )


def original(item):
    if checksum(item.original) != item.digest:
        raise Conflict("原文校验失败，请联系货代。")
    return item.original
