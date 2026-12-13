# SPDX-FileCopyrightText: 2026 yangbobo2021
"""An employee chooses a verified recipient. Only this grant can collect the delivery."""

from django.db.models import F, Q
from django.utils import timezone

from ..access import record_event, revise
from ..boards.forms import Lookup
from ..boards.freight import ensure
from ..models import Membership, Stage
from .models import ClientAccess


def named(rows, req, customer, job=None, rights=()):
    internal = Membership.objects.filter(workspace=req.workspace, active=True).values("user_id")
    rows = rows.filter(
        customer=customer,
        customer__active=True,
        customer__duplicate_of=None,
        customer__relations__icontains='"customer"',
        user__is_active=True,
        username=F("user__username"),
        state="active",
        verified_by__isnull=False,
        verified_at__isnull=False,
        until__gte=timezone.localdate(),
    ).exclude(user_id__in=internal)
    for scope in rights:
        rows = rows.filter(permissions__icontains='"' + scope + '"')
    if not job:
        return rows.filter(scope="account")
    allowed = Q(
        scope="selected",
        selected__shipment=job,
        selected__workspace=req.workspace,
        selected__ended_at=None,
    )
    if job.stage != Stage.DRAFT:
        allowed |= Q(scope="account")
    return rows.filter(allowed).distinct()


def recipients(rows, req, n):
    if not n or n.audience != "customer" or n.recipient_id != n.shipment.customer_id:
        return rows.none()
    v = n.editions.get(revision=n.revision)
    return named(
        rows, req, n.recipient, n.shipment, ("track", "documents") if v.pack_id else ("track",)
    )


def label(a):
    return f"{a.contact} · {a.username} · {a.number} · {a.until}"


CONTACTS = Lookup(ClientAccess, ("number", "username", "contact"), label, recipients)


def publish(req, n, v, contact, evidence):
    from ..dispatches.service import mark_sent

    ensure(
        recipients(ClientAccess.objects.filter(workspace=req.workspace), req, n)
        .filter(pk=contact.pk)
        .exists(),
        "请核对本票客户联系人及其查货和文件权限。",
    )
    ensure(not v.pack_id or not hasattr(v.pack, "broker_bundle"), "报关行交单不对客户发布。")
    reference = f"PORTAL-{n.number}-{v.revision}"
    mark_sent(
        req,
        n,
        v,
        channel="portal",
        at=timezone.now(),
        reference=reference,
        evidence=evidence,
        portal=contact,
    )
    record_event(
        req,
        n,
        "portal_publish",
        version=v.revision,
        digest=v.digest,
        access=contact.number,
        contact=contact.contact,
    )


def hide(req, n, v, evidence):
    from ..dispatches.models import DispatchLog

    ensure(v.portal_id and not v.hidden_at, "本版已不可见。")
    stamp = timezone.now()
    revise(v, hidden_at=stamp)
    revise(n)
    DispatchLog.objects.create(
        workspace=req.workspace,
        edition=v,
        actor=req.member,
        kind="hide",
        at=stamp,
        explanation=evidence,
    )
    record_event(req, n, "portal_hide", version=v.revision, access=v.portal_id, evidence=evidence)
