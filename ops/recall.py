# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Workspace-local retrieval from previously reviewed enquiries.

Small, sender-specific TF-IDF index rebuilt on demand. No vectors or text
are sent out or kept in a shared service. Deliberately skip amounts, dates,
identifiers and unsupported guesses even for very similar mail.
"""

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .access import Conflict
from .checks import normalize
from .models import Customer, Enquiry

STABLE = (
    "mode",
    "direction",
    "category",
    "origin",
    "destination",
    "equipment",
    "incoterm",
    "goods",
    "shipper",
    "consignee",
)


def tokens(mail):
    text = unicodedata.normalize(
        "NFKC", f"{mail.subject} {mail.subject} {mail.body[:2400]}"
    ).lower()
    result = Counter()
    for word in re.findall(r"[a-z]{2,}|[\u3400-\u9fff]{2,}", text):
        if word.isascii():
            result[word] += 1
        else:
            result.update(word[i : i + 2] for i in range(len(word) - 1))
    return result


def neighbours(target, history):
    bags = [tokens(target), *(tokens(obj) for obj in history)]
    if len(bags[0]) < 4:
        return []
    frequency = Counter(word for bag in bags for word in bag)

    def weights(bag):
        vector = {
            w: (1 + math.log(n)) * (1 + math.log((1 + len(bags)) / (1 + frequency[w])))
            for w, n in bag.items()
        }
        length = math.sqrt(sum(x * x for x in vector.values())) or 1
        return {key: value / length for key, value in vector.items()}

    query = weights(bags[0])
    result = []
    for record, bag in zip(history, bags[1:], strict=True):
        if len(bag.keys() & query.keys()) < 4:
            continue
        vector = weights(bag)
        score = sum(query[word] * vector.get(word, 0) for word in query)
        if score >= 0.40:
            result.append((record, score))
    return sorted(result, key=lambda item: -item[1])[:5]


def recommend(item):
    if item.state != "new" or not item.sender or item.reviewed_by_id:
        return None
    matches = list(
        Customer.objects.filter(
            workspace_id=item.workspace_id, active=True, email__iexact=item.sender
        ).values("id", "name")[:2]
    )
    if len(matches) != 1:
        return None
    customer = matches[0]
    history = list(
        Enquiry.objects.filter(
            workspace_id=item.workspace_id,
            customer_id=customer["id"],
            sender__iexact=item.sender,
            state__in=("reviewed", "quoted", "won"),
            reviewed_by__isnull=False,
            reviewed_at__gte=timezone.now() - timedelta(days=365),
        )
        .exclude(pk=item.pk)
        .only("number", "subject", "body", "fields", "recalled", "version")
        .order_by("-reviewed_at", "-id")[:80]
    )
    if len(history) < 2:
        return None
    ranked = neighbours(item, history)
    related = [
        (record, score)
        for record, score in ranked
        if all(
            not item.fields.get(key)
            or not record.fields.get(key)
            or record.fields[key] == item.fields[key]
            for key in ("mode", "direction", "category", "origin", "destination", "equipment")
        )
    ]
    if len(related) < 2:
        return None
    suggestions = {}
    for key in STABLE:
        if item.fields.get(key) or item.candidates.get(key):
            continue
        # Do not treat a suggestion accepted verbatim in the past as independent evidence.
        examples = [
            (r, score)
            for r, score in related
            if r.fields.get(key) and r.recalled.get(key) != r.fields[key]
        ]
        choices = {normalize(key, r.fields[key]) for r, _ in examples}
        if len(choices) != 1 or len(examples) < 2:
            continue
        value = examples[0][0].fields[key]
        if key in ("origin", "destination") and value in (
            item.fields.get("origin"),
            item.fields.get("destination"),
        ):
            continue
        suggestions[key] = {
            "value": value,
            "examples": [
                {
                    "number": r.number,
                    "id": r.pk,
                    "version": r.version,
                    "similarity": round(score * 100),
                }
                for r, score in examples
            ],
        }
    if not suggestions:
        return None
    result = {"customer": customer, "suggestions": suggestions}
    result["signature"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


def validate_recall(payload, item, customer, fields):
    inherited = {key: value for key, value in item.recalled.items() if fields.get(key) == value}
    if payload is None:
        return inherited, {}
    if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
        raise ValidationError("请检查已采纳的历史建议。")
    latest = recommend(item)
    if not latest or latest["signature"] != payload.get("signature"):
        raise Conflict("历史委托已变更，请刷新后核实补全依据。")
    if not customer or customer.pk != latest["customer"]["id"]:
        raise ValidationError("补全建议与所选客户不符，请还原并重新核对。")
    keys = payload["keys"]
    if not keys or not all(isinstance(k, str) and k in latest["suggestions"] for k in keys):
        raise ValidationError("历史建议字段无效。")
    shown = {k: latest["suggestions"][k] for k in keys}
    accepted = {k: s["value"] for k, s in shown.items() if fields.get(k) == s["value"]}
    adjusted = [k for k in shown if k not in accepted]
    return accepted, {"recall": {"shown": shown, "accepted": list(accepted), "adjusted": adjusted}}
