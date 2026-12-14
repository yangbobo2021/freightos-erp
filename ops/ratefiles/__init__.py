# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Prepare externally supplied prices for use as ordinary office rates."""

from ..access import SALES
from ..models import Role

READERS = (*SALES, Role.AUDITOR)
