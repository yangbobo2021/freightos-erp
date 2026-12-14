# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Keep manual entries and grouped bills from claiming the same reference."""

import unicodedata
from hashlib import sha256

from ..access import Conflict
from ..models import Charge
from .models import BillCredit, FreightBill


def key(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def identity(direction, party, ref):
    return sha256("\0".join(map(key, (direction, party, ref))).encode()).hexdigest()


def check_reference(workspace, direction, party, ref, *, own=None, manual=False):
    digest = identity(direction, party, ref)
    from ..opening.models import OpeningBalance

    if OpeningBalance.objects.filter(workspace=workspace, identity=digest, active=True).exists():
        raise Conflict("此编号已用于期初往来，请检查待复核或已转入的原单。")
    if FreightBill.objects.filter(workspace=workspace, identity=digest).exclude(pk=own).exists():
        raise Conflict("该往来方的账单号已登记，请从原账单办理。")
    if BillCredit.objects.filter(
        workspace=workspace, identity=digest, state__in=["pending", "approved"]
    ).exists():
        raise Conflict("此编号已用于账单更正。")
    if not manual:
        # Legacy individual entries may share a reference within one physical statement.
        possible = (
            Charge.objects.filter(workspace=workspace, direction=direction, invoice__iexact=ref)
            .exclude(state="estimated")
            .values_list("party", flat=True)
        )
        if any(key(c) == key(party) for c in possible):
            raise Conflict("此编号已有单票登记，请先核对原凭据。")
    return digest


def reservation(charge):
    if hasattr(charge, "current_bill"):
        return next(iter(charge.current_bill), None)
    return charge.bill_lines.filter(reserved=True).select_related("bill").first()
