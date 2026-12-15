# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Content fingerprints cover both the actor and the exact business state."""

from datetime import UTC

from ..foundation.fingerprints import digest


def operation_seal(op):
    return digest(
        [
            str(op.uid),
            op.workspace_id,
            op.actor_id,
            op.username,
            op.authority,
            op.source,
            op.reasoning,
            op.context,
            op.events,
            op.happened_at.astimezone(UTC),
        ]
    )


def revision_seal(row):
    return digest(
        [
            row.workspace_id,
            row.resource,
            row.target,
            row.ordinal,
            row.previous,
            row.operation.seal,
            row.before,
            row.after,
        ]
    )


def event_seal(event):
    return digest(
        [
            event.pk,
            event.workspace_id,
            event.user_id,
            event.resource,
            event.target,
            event.action,
            event.label,
            event.created_at.astimezone(UTC),
            event.changes,
        ]
    )
