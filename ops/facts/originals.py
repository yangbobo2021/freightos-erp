# SPDX-FileCopyrightText: 2026 yangbobo2021
import hashlib
from datetime import timedelta

from django.utils import timezone

from .models import Custody, EvidencePolicy, Original


def hold_until(rule, now):
    if rule and rule.retention_days is not None:
        return now + timedelta(days=rule.retention_days)


def retain(item, field, actor, raw):
    content = bytes(raw)
    sha = hashlib.sha256(content).hexdigest()
    scope = dict(
        workspace_id=item.workspace_id,
        resource=item._meta.model_name,
        target=item.pk,
        slot=field.name,
        sha256=sha,
    )
    entry = Original.objects.filter(**scope).order_by("-pk").first()
    if entry is None:
        name = getattr(item, "filename", "") or getattr(item, "source_name", "")
        mime = getattr(item, "mime", "") or "application/octet-stream"
        if field.name == "original" and name.lower().endswith(".eml"):
            mime = "message/rfc822"
        rule = EvidencePolicy.objects.filter(workspace_id=item.workspace_id).first()
        entry = Original.objects.create(
            **scope,
            payload=content,
            size=len(content),
            mime=mime,
            filename=name or f"{scope['resource']}-{item.pk}-{field.name}.bin",
            retention_until=hold_until(rule, timezone.now()),
        )
        Custody.objects.create(
            workspace_id=item.workspace_id,
            item=entry,
            action="retain",
            actor=actor,
            details=dict(sha256=sha, size=entry.size, policy=rule.version if rule else None),
        )
    return dict(original=str(entry.uid), size=entry.size, sha256=sha)


def unavailable():
    from rest_framework.exceptions import APIException

    error = APIException("原件已处置或校验不通过，不能下载。")
    error.status_code = 409
    return error


def read_bytes(item):
    if item.disposed_at or item.payload is None:
        raise unavailable()
    raw = bytes(item.payload)
    if len(raw) != item.size or hashlib.sha256(raw).hexdigest() != item.sha256:
        raise unavailable()
    return raw
