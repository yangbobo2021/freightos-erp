# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exact sender and confirmed name variants for intake. Fuzzy hits stay in identity review."""

import re

from django.db.models import CharField, F, Q, Value

from ..models import Customer
from .models import DirectorySite
from .validation import normalized


def by_mail(workspace_id, emails):
    if not emails:
        return Customer.objects.none()
    predicate = Q()
    for address in emails:
        if address:
            predicate |= Q(email__iexact=address)
    if not predicate:
        return Customer.objects.none()
    sites = DirectorySite.objects.filter(predicate, workspace_id=workspace_id, active=True).values(
        "party_id"
    )
    return Customer.objects.filter(workspace_id=workspace_id, active=True).filter(
        predicate | Q(pk__in=sites)
    )


def contains(text, name):
    token = normalized(name)
    if len(token) < 3:
        return False
    if token.isascii():
        return re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", text) is not None
    return token in text


def identify(ws, text, emails):
    pool = Customer.objects.filter(workspace=ws, active=True)
    field = Q(text__icontains=F("name")) | (~Q(local_name="") & Q(text__icontains=F("local_name")))
    names = pool.annotate(text=Value(text, output_field=CharField())).filter(field).values("pk")
    options = set(by_mail(ws.pk, emails).values_list("id", flat=True).order_by("pk")[:2])
    body = normalized(text)
    if len(options) > 1:
        return None
    for record in (
        pool.filter(Q(pk__in=names) | ~Q(aliases=[]))
        .only("pk", "name", "aliases", "local_name")
        .iterator(chunk_size=300)
    ):
        if any(contains(body, k) for k in (record.name, record.local_name, *record.aliases)):
            options.add(record.pk)
        if len(options) > 1:
            return None
    if len(options) == 1:
        org = pool.get(pk=next(iter(options)))
        if "customer" in org.relations:
            return org
    return None
