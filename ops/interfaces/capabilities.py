# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Composition root for enabled product paths. No conversational rules live here."""

from ..actions.directory import Directory
from ..billing import paths as accounting
from ..boards import paths as bookings
from ..dossiers import paths as documents
from ..metrics import paths as analytics
from ..rfq import paths as procurement
from ..sales import paths as sales
from . import commands

MODULES = (procurement, sales, bookings, documents, accounting, analytics)


def directory(request, en):
    return Directory(
        request.member.role,
        commands.for_member(request),
        (path for module in MODULES for path in module.PATHS),
        {k: v for module in MODULES for k, v in module.SUGGESTIONS.items()},
        en=en,
    )
