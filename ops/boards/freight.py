# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Shared party, route, unit and quantity conventions across industry modules."""

from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256

from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer

from ..models import Customer, Membership, Shipment, Stage
from ..movement import UNITS, Category, Direction, Mode
from ..regions import master_data
from .forms import Lookup, choice, number


def ensure(condition, msg):
    if not condition:
        raise ValidationError(msg)


def digest(*values):
    return sha256(JSONRenderer().render(values)).hexdigest()


def rounded(value, places=3):
    return Decimal(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def amount_text(value):
    if value is None:
        return ""
    plain = format(value, "f")
    return plain.rstrip("0").rstrip(".") if "." in plain else plain


def lane(obj):
    return f"{obj.origin} → {obj.destination}"


def names(enum, english):
    return {
        val.value: f"{val.label}|{name}" for val, name in zip(enum, english.split("/"), strict=True)
    }


PARTIES = Lookup(
    Customer,
    ("name", "number", "contact", "email"),
    lambda c: f"{c.name} · {c.number}",
    {"active": True},
)
STAFF_REF = Lookup(
    Membership,
    ("user__username", "user__first_name"),
    lambda m: f"{m.user.first_name} · {m.user.username}",
    lambda q, req, obj: q.filter(active=True).select_related("user"),
)
JOBS = Lookup(
    Shipment,
    ("number", "customer_name", "hbl", "booking", "reference"),
    lambda j: f"{j.number} · {j.customer_name} · {lane(j)}",
    lambda q, req, obj: q.exclude(stage__in=[Stage.CLOSED, Stage.CANCELLED]),
)
MODES = names(Mode, "Ocean/Air/Road/Rail/Inland waterway/Multimodal/Parcel")
DIRECTIONS = names(Direction, "Export/Import/Domestic/Transit/Cross trade")
CATEGORIES = names(
    Category,
    "General/Temperature controlled/Perishable/Medical/Hazardous/Valuable/Fragile/Liquid/Bulk/Project cargo/Vehicle/Live animals/Food/Electronics/Apparel/Bonded/Mail/Personal effects/Special",
)
EQUIPMENT = {code: code for codes in UNITS.values() for code in codes}
INCOTERMS = {x: x for x in "EXW FCA FAS FOB CFR CIF CPT CIP DAP DPU DDP".split()}


def country(key="country", title="原产地|Country of origin", **kw):
    return choice(
        key,
        title,
        {
            k: [k + " · " + v["zh"], k + " · " + v["en"]]
            for k, v in master_data()["countries"].items()
        },
        **kw,
    )


def currency(key="currency", title="币种|Currency", **kw):
    return choice(key, title, {k: k for k in master_data()["currencies"]}, **kw)


def qty(key="quantity", title="数量|Quantity", lo="0.001", **kwargs):
    return number(key, title, lo=lo, hi="999999999.999", **kwargs)


def money(key, title, lo="0.001", **kwargs):
    return number(key, title, lo=lo, hi="99999999999999.999", places=3, **kwargs)


def priced(value, code):
    return rounded(value, master_data()["currencies"][code]["precision"])


def canonical_digest(*values):
    """A stable hash for JSON persisted and reloaded through both SQLite and PostgreSQL."""
    import json

    from django.core.serializers.json import DjangoJSONEncoder

    payload = json.dumps(
        values,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        cls=DjangoJSONEncoder,
        allow_nan=False,
    )
    return sha256(payload.encode("utf-8")).hexdigest()
