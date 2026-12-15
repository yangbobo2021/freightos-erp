# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Canonical DRF values for comparing existing business snapshots."""

import hashlib
import json

from rest_framework.renderers import JSONRenderer


def native(data):
    return json.loads(JSONRenderer().render(data))


def digest(data):
    return hashlib.sha256(
        json.dumps(native(data), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
