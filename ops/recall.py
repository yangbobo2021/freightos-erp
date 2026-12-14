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
from .airports import airport_code
from .checks import normalize
from .directory.match import by_mail
from .models import Enquiry
from .movement import UNITS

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


def neighbours(target, history, *, limit=5):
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
    return sorted(result, key=lambda item: -item[1])[:limit]


PROFILE = ("mode", "direction", "category", "origin", "destination", "equipment")
SAMPLE = 80
EXAMPLES = 5
DAYS = 365


def same(key, value, original):
    return bool(value and original and normalize(key, value) == normalize(key, original))


def anchors(item, overrides):
    pins = {k: v for k, v in item.fields.items() if k in PROFILE}
    if overrides:
        for key in PROFILE:
            if key in overrides:
                value = overrides[key] or ""
                pins[key] = (
                    value.strip().lower()
                    if key in ("mode", "direction", "category")
                    else value.strip().upper()
                )
    if pins.get("mode") == "air":
        for key in ("origin", "destination"):
            if len(pins.get(key, "")) == 3:
                pins[key] = airport_code(pins[key])
    return pins


def compatible(pins, row):
    if any(v and row.fields.get(k) and not same(k, row.fields[k], v) for k, v in pins.items()):
        return False
    combined = {k: pins.get(k) or row.fields.get(k) for k in PROFILE}
    mode, unit = combined["mode"], combined["equipment"]
    if mode and unit and unit not in UNITS.get(mode, ()):
        return False
    start, end = combined["origin"], combined["destination"]
    if (
        start
        and end
        and (start == end or combined["direction"] == "domestic" and start[:2] != end[:2])
    ):
        return False
    return True


def context(item):
    if item.state != "new" or not item.sender or item.reviewed_by_id:
        return None
    matches = list(
        by_mail(item.workspace_id, [item.sender]).values("id", "name", "version", "relations")[:2]
    )
    if len(matches) != 1 or "customer" not in matches[0]["relations"]:
        return None
    if item.customer_id and matches[0]["id"] != item.customer_id:
        return None
    return {k: v for k, v in matches[0].items() if k != "relations"}


def sample(item, customer):
    return list(
        Enquiry.objects.filter(
            workspace_id=item.workspace_id,
            customer_id=customer["id"],
            sender__iexact=item.sender,
            state__in=("reviewed", "quoted", "won"),
            reviewed_by__isnull=False,
            reviewed_at__gte=timezone.now() - timedelta(days=DAYS),
        )
        .exclude(pk=item.pk)
        .select_related("reuse")
        .only(
            "number",
            "subject",
            "body",
            "fields",
            "recalled",
            "version",
            "reviewed_at",
            "reuse__version",
            "reuse__disabled",
        )
        .order_by("-reviewed_at", "-id")[: SAMPLE + 1]
    )


def example(row, score):
    return dict(
        number=row.number,
        id=row.pk,
        version=row.version,
        similarity=round(score * 100),
        reviewed_at=row.reviewed_at.isoformat(),
    )


def examine(item, overrides=None, *, customer=None):
    """Limit the number of displayed examples only after checking every eligible source."""
    customer = customer or context(item)
    if not customer:
        return None, None
    pool = sample(item, customer)
    if not pool:
        return None, None
    ranked = neighbours(item, pool[:SAMPLE], limit=None)
    pins = anchors(item, overrides)
    ambiguous = any(
        len({normalize(key, choice["value"]) for choice in item.candidates.get(key, [])}) > 1
        for key in PROFILE
    )
    related = [] if ambiguous else [(r, score) for r, score in ranked if compatible(pins, r)]
    scope = dict(
        days=DAYS,
        limit=SAMPLE,
        sampled=min(SAMPLE, len(pool)),
        limited=len(pool) > SAMPLE,
        similar=len(ranked),
        comparable=len(related),
        ambiguous=ambiguous,
        conflicts=[],
        insufficient=[],
        copied={},
        disabled={},
    )
    if not related:
        return None, scope
    suggestions = {}
    for key in STABLE:
        if item.fields.get(key) or item.candidates.get(key):
            continue
        examples = []
        for row, score in related:
            value = row.fields.get(key)
            if not value:
                continue
            rule = getattr(row, "reuse", None)
            if rule and key in rule.disabled:
                scope["disabled"][key] = scope["disabled"].get(key, 0) + 1
            elif same(key, value, row.recalled.get(key)):
                scope["copied"][key] = scope["copied"].get(key, 0) + 1
            else:
                examples.append((row, score))
        choices = {normalize(key, r.fields[key]) for r, _ in examples}
        if len(choices) > 1:
            scope["conflicts"].append(key)
            continue
        if len(examples) < 2:
            if examples or key in scope["disabled"] or key in scope["copied"]:
                scope["insufficient"].append(key)
            continue
        value = examples[0][0].fields[key]
        if key in ("origin", "destination") and value == pins.get(
            "origin" if key == "destination" else "destination"
        ):
            continue
        suggestions[key] = dict(
            value=value,
            support=len(examples),
            evidence=hashlib.sha256(
                json.dumps([(r.pk, r.version) for r, _ in examples]).encode()
            ).hexdigest(),
            examples=[example(r, score) for r, score in examples[:EXAMPLES]],
        )
    if not suggestions:
        return None, scope
    result = {"customer": customer, "suggestions": suggestions}
    versions = [
        (r.pk, r.version, rule.version if (rule := getattr(r, "reuse", None)) else 0)
        for r, _ in related
    ]
    witness = [item.pk, item.version, result, scope, versions]
    result["signature"] = hashlib.sha256(json.dumps(witness, sort_keys=True).encode()).hexdigest()
    return result, scope


def recommend(item, overrides=None):
    return examine(item, overrides)[0]


def validate_recall(payload, item, customer, fields, overrides=None):
    inherited = {
        key: fields[key]
        for key, value in item.recalled.items()
        if same(key, fields.get(key), value)
    }
    if payload is None:
        return inherited, {}
    if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
        raise ValidationError("请检查已采纳的历史建议。")
    latest = recommend(item, overrides)
    if not latest or latest["signature"] != payload.get("signature"):
        raise Conflict("历史委托已变更，请刷新后核实补全依据。")
    if not customer or customer.pk != latest["customer"]["id"]:
        raise ValidationError("补全建议与所选客户不符，请还原并重新核对。")
    keys = payload["keys"]
    if (
        not keys
        or len(keys) > len(STABLE)
        or not all(isinstance(k, str) and k in latest["suggestions"] for k in keys)
        or len(set(keys)) != len(keys)
    ):
        raise ValidationError("历史建议字段无效。")
    shown = {k: latest["suggestions"][k] for k in keys}
    accepted = {k: fields[k] for k, s in shown.items() if same(k, fields.get(k), s["value"])}
    if accepted and overrides is None:
        # Inbox evidence was produced before manual edits. Validate that the
        # remaining inherited values are still supported on the revised route.
        changes = {
            k: v
            for k, v in fields.items()
            if k in PROFILE and k not in accepted and item.fields.get(k) != v
        }
        if changes:
            checked = recommend(item, changes)
            if not checked or any(
                not same(k, v, checked["suggestions"].get(k, {}).get("value"))
                for k, v in accepted.items()
            ):
                raise Conflict("适用条件已变化，请清除不再匹配的历史建议并核实本票资料。")
            shown.update({k: checked["suggestions"][k] for k in accepted})
    adjusted = [k for k in shown if k not in accepted]
    return {**inherited, **accepted}, {
        "recall": {"shown": shown, "accepted": list(accepted), "adjusted": adjusted}
    }
