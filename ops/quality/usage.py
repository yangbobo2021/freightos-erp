# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Non-content measurements from one provider attempt, isolated between requests."""

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, localcontext
from time import monotonic_ns

from django.conf import settings

from ..regions import master_data

slot = ContextVar("provider_usage", default=None)
TOKEN_RATE = re.compile(r"\d{1,9}(?:\.\d{1,9})?")
MODEL = re.compile(r"[A-Za-z0-9_.:-]{1,120}")
FIELDS = ("input", "cached", "output")


@contextmanager
def observe():
    values = {}
    token = slot.set(values)
    started = monotonic_ns()
    try:
        yield values
    finally:
        values["elapsed_ms"] = max(0, (monotonic_ns() - started) // 1000000)
        slot.reset(token)


def estimate(model, usage):
    try:
        raw = json.loads(settings.MODEL_TARIFFS)
    except (ValueError, TypeError):
        return
    price = raw.get(model) if isinstance(raw, dict) else None
    if (
        not isinstance(price, dict)
        or not isinstance(price.get("currency"), str)
        or price["currency"] not in master_data()["currencies"]
    ):
        return
    if not isinstance(price.get("edition"), str) or not MODEL.fullmatch(price["edition"]):
        return
    if any(not TOKEN_RATE.fullmatch(str(price.get(k))) for k in FIELDS):
        return
    # Cache writes, non-standard tiers and unknown cache usage need their own prices.
    if (
        usage.get("cache_write")
        or usage.get("cached") is None
        or usage.get("service_tier") not in (None, "default", "auto")
    ):
        return
    with localcontext() as ctx:
        ctx.prec = 54
        rates = {k: str(price[k]) for k in FIELDS}
        counts = {**usage, "input": usage["input"] - usage["cached"]}
        amount = sum(Decimal(rates[k]) * counts[k] for k in FIELDS) / Decimal(1000000)
    return dict(
        edition=price["edition"],
        currency=price["currency"],
        per_million=rates,
        amount=format(amount, "f"),
    )


def valid(value):
    return type(value) is int and 0 <= value < 10**12


def accept(response):
    """Strict allow-list. No prompts, completions, request identifiers or provider headers."""
    values = slot.get()
    if values is None or not isinstance(response, dict):
        return
    model = response.get("model")
    if isinstance(model, str) and MODEL.fullmatch(model):
        values["served_model"] = model
    u = response.get("usage")
    if not isinstance(u, dict):
        return
    tokens = u.get("input_tokens")
    output = u.get("output_tokens")
    if (
        not valid(tokens)
        or not valid(output)
        or u.get("total_tokens", tokens + output) != tokens + output
    ):
        return
    details = u.get("input_tokens_details") or {}
    if not isinstance(details, dict):
        return
    cached, written = details.get("cached_tokens"), details.get("cache_write_tokens", 0)
    if (
        cached is not None
        and (not valid(cached) or cached > tokens)
        or not valid(written)
        or written > tokens
    ):
        return
    tier = response.get("service_tier")
    if tier is not None and (not isinstance(tier, str) or not MODEL.fullmatch(tier)):
        return
    usage = dict(input=tokens, cached=cached, cache_write=written, output=output, service_tier=tier)
    values["usage"] = usage
    if "served_model" in values:
        price = estimate(values["served_model"], usage)
        if price:
            values["estimate"] = price
