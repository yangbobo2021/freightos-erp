# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Check that a long-running read still belongs to the same live user and source."""

from contextlib import contextmanager

from django.db import transaction
from rest_framework.exceptions import APIException, PermissionDenied

from ..access import Conflict, record_event
from ..continuity.gate import serving
from ..facts.capture import recording
from ..foundation import providers
from ..foundation.tracking import active_write
from ..models import Attachment, Document, Membership, Stage, Workspace


class Paused(APIException):
    status_code = 503
    default_detail = "该实例已暂停服务，请联系管理员。"


@contextmanager
def finish(request, *, external=False):
    with transaction.atomic():
        if not serving(writer=True):
            raise Paused()
        ws = Workspace.objects.select_for_update().get(pk=request.workspace.pk)
        if not Membership.objects.filter(
            workspace=ws,
            pk=request.member.pk,
            user=request.user,
            user__is_active=True,
            active=True,
            role=request.member.role,
            version=request.member.version,
        ).exists() or (external and not providers.enabled(ws)):
            raise PermissionDenied()
        if active_write.get():
            yield
        else:
            with recording() as journal:
                yield
                journal.finish(request)


def register(request, source, action, *, attachment=None, **facts):
    with finish(request, external=action == "model_extract"):
        current = type(source).objects.filter(
            pk=source.pk, workspace=request.workspace, version=source.version
        )
        if isinstance(source, Document):
            current = current.filter(
                archived_reason="", checksum=source.checksum, shipment__workspace=request.workspace
            ).exclude(shipment__stage__in=Stage.terminal())
            facts["checksum"] = source.checksum
        else:
            current = current.exclude(state__in=("won", "archived"))
        if not current.exists():
            raise Conflict()
        if attachment is not None:
            if not Attachment.objects.filter(
                workspace=request.workspace,
                pk=attachment.pk,
                version=attachment.version,
                enquiry=source,
                replaced_by=None,
                checksum=attachment.checksum,
            ).exists():
                raise Conflict()
            facts.update(attachment=attachment.pk, checksum=attachment.checksum)
        return record_event(
            request,
            source,
            action,
            version=source.version,
            operator_version=request.member.version,
            **facts,
        )
