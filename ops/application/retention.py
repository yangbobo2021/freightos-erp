# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Only retained evidence is subject to these rules. Never edit an operating document."""

from datetime import datetime, timedelta

from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import Conflict, record_event, revise
from ..adapters import vault
from ..facts.history import validate, versions
from ..facts.models import Custody, EvidencePolicy, Original
from ..facts.originals import read_bytes, unavailable
from ..foundation.fingerprints import digest


def policy(ws):
    return EvidencePolicy.objects.filter(workspace=ws).first() or EvidencePolicy(
        workspace=ws, version=0
    )


def configure(req, rule, data, reason):
    ws = req.workspace
    if data["storage"] not in vault.enabled():
        raise ValidationError("请先在部署环境启用这个归档位置。")
    days = data["retention_days"]
    if data["immutable"] and (data["storage"] != "s3" or not days):
        raise ValidationError("不可变归档需要启用对象锁和有限的保留期限。")
    if days and data["archive_days"] is not None and days <= data["archive_days"]:
        raise ValidationError("归档日期须早于保留到期日。")
    revise(rule, **data)
    if days:
        # A policy shortening cannot reduce an already promised term.
        end = F("created_at") + timedelta(days=days)
        Original.objects.filter(workspace=ws, disposed_at=None).filter(
            Q(retention_until=None) | Q(retention_until__lt=end)
        ).update(retention_until=end, version=F("version") + 1, updated_at=timezone.now())
    record_event(req, rule, "retention_policy", reason=reason, version=rule.version, **data)


def deadline(item, rule):
    if not rule.retention_days:
        return None
    dates = [item.created_at + timedelta(days=rule.retention_days)]
    if item.retention_until:
        dates.append(item.retention_until)
    if value := item.location.get("locked_until"):
        dates.append(datetime.fromisoformat(value))
    return max(dates)


def due(item, rule):
    if item.archived_at or item.disposed_at or rule.archive_days is None or item.pending:
        return False
    return timezone.now() >= item.created_at + timedelta(days=rule.archive_days)


def eligible(item, rule):
    limit = deadline(item, rule)
    return bool(
        limit
        and timezone.now() >= limit
        and item.archived_at
        and not item.disposed_at
        and not item.hold
    )


def preview(item, rule):
    return digest(
        [
            str(item.uid),
            item.workspace_id,
            item.resource,
            item.target,
            item.version,
            item.sha256,
            item.location,
            item.hold,
            rule.version,
            deadline(item, rule),
        ]
    )


def log(req, item, action, why, **details):
    custody = Custody.objects.create(
        workspace=req.workspace,
        item=item,
        actor=req.user,
        action=action,
        reason=why,
        details=dict(version=item.version, sha256=item.sha256, **details),
    )
    record_event(
        req,
        item,
        "retained_" + action,
        item.filename,
        uid=item.uid,
        reason=why,
        version=item.version,
        sha256=item.sha256,
        custody=custody.pk,
        **details,
    )


def check_identity(item):
    tag = dict(original=str(item.uid), size=item.size, sha256=item.sha256)
    for revision in versions(item.workspace, item.resource, item.target).iterator(chunk_size=20):
        if any((img or {}).get(item.slot) == tag for img in (revision.after, revision.before)):
            if validate(revision):
                return
            break
    raise unavailable()


def locked_location(item):
    return (item.workspace_id, item.uid, item.sha256, item.location)


def archive(req, item, rule, why):
    if item.archived_at or item.disposed_at or item.pending:
        raise Conflict()
    check_identity(item)
    raw = read_bytes(item)
    now = timezone.now()
    until = None
    location = {"storage": "database"}
    if rule.storage != "database":
        if rule.immutable:
            until = deadline(item, rule)
            if until <= now + timedelta(minutes=1):
                until = (now + timedelta(days=rule.retention_days + 1)).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
            elif until.microsecond:
                until = (until + timedelta(seconds=1)).replace(microsecond=0)
        try:
            location = vault.put(
                item.workspace_id, item.uid, item.sha256, raw, rule.storage, until, bool(item.hold)
            )
        except Exception as exc:
            raise unavailable() from exc
    revise(
        item,
        archived_at=now,
        location=location,
        retention_until=until or deadline(item, rule) or item.retention_until,
        payload=raw if rule.storage == "database" else None,
    )
    log(req, item, "archive", why, storage=rule.storage, policy=rule.version)


def freeze(req, item, hold, why):
    if item.disposed_at or bool(item.hold) == hold:
        raise Conflict()
    if item.location.get("locked_until"):
        try:
            vault.freeze(*locked_location(item), hold)
        except Exception as exc:
            raise unavailable() from exc
    cancelled = item.pending
    revise(item, hold=why if hold else "", pending={})
    log(req, item, "hold" if hold else "release", why, cancelled=cancelled)


def schedule(req, item, rule, why, confirmation):
    if item.pending or not eligible(item, rule) or preview(item, rule) != confirmation:
        raise Conflict("原件仍受保护或处置预览已变化。")
    check_identity(item)
    read_bytes(item)
    decision = dict(
        policy=rule.version,
        by=req.member.pk,
        authority=req.member.version,
        version=item.version + 1,
        confirmation=confirmation,
        sha256=item.sha256,
        location=item.location,
        at=timezone.now().isoformat(),
        reason=why,
    )
    revise(item, pending=decision)
    log(req, item, "scheduled", why, decision=decision)


def cancel(req, item, why):
    if not item.pending or item.disposed_at:
        raise Conflict()
    pending = item.pending
    revise(item, pending={})
    log(req, item, "cancelled", why, cancelled=pending)


def dispose(req, item, rule):
    # This worker only reads decisions already committed by the authenticated UI.
    from ..foundation.models import Membership, Role

    plan = item.pending
    if (
        not plan
        or not eligible(item, rule)
        or (plan["version"], plan["policy"], plan["sha256"], plan["location"])
        != (item.version, rule.version, item.sha256, item.location)
        or not Membership.objects.filter(
            workspace=req.workspace,
            pk=plan["by"],
            active=True,
            user__is_active=True,
            version=plan["authority"],
            role=Role.ADMIN,
        ).exists()
    ):
        raise Conflict("原件仍受保护或处置预览已变化。")
    check_identity(item)
    if item.location["storage"] != "database":
        try:
            vault.remove(*locked_location(item))
        except Exception as exc:
            raise unavailable() from exc
    else:
        read_bytes(item)
    revise(item, payload=None, pending={}, disposed_at=timezone.now())
    log(req, item, "disposed", plan["reason"], decision=plan)
