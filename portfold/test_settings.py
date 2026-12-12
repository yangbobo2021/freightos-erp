# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Opt-in for the isolated Django test runner. Release checks use the normal settings."""

from .settings import *  # noqa: F403
from .settings import DATABASES, PRODUCTION

if PRODUCTION:
    raise RuntimeError("Test settings are not supported for production.")

DATABASES["default"].setdefault("TEST", {})["MIGRATE"] = False
