# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise active and retained duties through real product transitions."""

import io

from django.core.management import call_command


def change_scope(workspace, *options, reason):
    workspace.refresh_from_db()
    call_command(
        "product_scope",
        "--workspace",
        str(workspace.pk),
        "--set",
        *options,
        "--revision",
        str(workspace.version),
        "--evidence",
        reason,
        stdout=io.StringIO(),
    )
    workspace.refresh_from_db()
