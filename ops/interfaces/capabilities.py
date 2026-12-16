# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Composition root for enabled product paths. No conversational rules live here."""

from ..actions.directory import Directory
from ..billing import paths as accounting
from ..rfq import paths as procurement
from . import commands

MODULES = (procurement, accounting)


def directory(request, en):
    return Directory(
        request.member.role,
        commands.for_member(request),
        (path for module in MODULES for path in module.PATHS),
        {k: v for module in MODULES for k, v in module.SUGGESTIONS.items()},
        en=en,
    )
