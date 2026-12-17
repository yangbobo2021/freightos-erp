# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve declarative UI paths and facts under today's grants; never trust a model URL."""

import re
from urllib.parse import urlencode

from ...access import Conflict
from ...application.history import permitted
from ...foundation.fingerprints import digest
from . import records

NUMBER = re.compile(r"(?<![a-z0-9])([a-z]{1,5})(\d{7,20})(?![a-z0-9])", re.I | re.ASCII)
QUOTED = re.compile(r'「([^」\n]+)」|【([^】\n]+)】|“([^”\n]+)”|"([^"\n]+)"')


def system_result(row):
    """Only the product can state an operational effect, in either model pass.

    Resolve this on trusted directory cards, including secondary steps. A
    record, a resolver and an editable draft are all optional for an action.
    """
    return row["kind"] in ("prepare", "inspect") or any(
        card.get("entry_only") or card.get("requires_receipt") for card in row["cards"]
    )


def sourced_labels(prose, cards, source):
    # A quoted control must occur in the actual product data or in the
    # user's question. Never let a model supply its own navigation target.
    if not cards:
        return True
    labels = [source]
    for card in cards:
        labels.extend(lines(card))
    return all(
        any(value.casefold() in text.casefold() for text in labels if text)
        for match in QUOTED.finditer(prose)
        for value in match.groups()
        if value
    )


def selection(ctx, path, source):
    if path.reference:
        targets = {
            (prefix + digits).upper()
            for prefix, digits in NUMBER.findall(source)
            if prefix.upper() == path.reference
        }
        if len(targets) > 1:
            return []
        if targets:
            # Never silently fall back to a page record for an inaccessible
            # or stale explicit number.
            return list(
                permitted(ctx.req, path.subject)
                .qs.filter(number=targets.pop())
                .values_list("pk", flat=True)[:2]
            )
    return records.chosen(ctx, path.subject)


def choose_record(ctx, card, path):
    card["selection_required"] = True
    if path.anchor:
        params = {}
        if ctx.carry and card["to"] == ctx.view.get("route") and card["to"] == "/rfqs":
            from ...rfq.query import Selection

            allowed = Selection().fields
            params = {
                k: v
                for k, v in ctx.view.get("filters", {}).items()
                if k in allowed and isinstance(v, str)
            }
        card["to"] += "?" + urlencode(dict(params, focus=path.anchor))
    return card


def inspect(ctx, key, prepare, source, *, related=False):
    card = ctx.catalog.card(key)
    path = ctx.catalog.paths.get(key)
    if not path or not path.inspect:
        return card
    selected = selection(ctx, path, source)
    if len(selected) != 1:
        return choose_record(ctx, card, path)
    pk = selected[0]

    def read(now):
        return path.inspect(path, ctx.req, pk, now, ctx.en, prepare)

    observation = read(ctx.now)
    if not observation:
        return choose_record(ctx, card, path)
    stamp = digest(observation)

    def check(now):
        if digest(read(now)) != stamp:
            raise Conflict()

    ctx.checks.append(check)
    current = {"kind": path.subject, "id": pk, "basis": observation["basis"]}
    previous = ctx.history.get("choice_target")
    screen = records.chosen(ctx, path.subject)
    if screen and screen != [pk]:
        card["changed"] = "explicit"
    elif previous and previous != current:
        card["changed"] = (
            "record"
            if previous.get("id") != pk or previous.get("kind") != path.subject
            else "version"
        )
    if not related:
        ctx.observed_choice = current
    card.update({k: v for k, v in observation.items() if k not in ("basis", "stage")})
    return card


def describe(card):
    """Fields allowed in the optional verification pass. No selected data or URLs."""
    static = {
        k: card[k]
        for k in ("key", "title", "route", "condition", "effect", "meaning", "step", "restricted")
        if k in card
    }
    if card.get("related"):
        static["related"] = True
    if card.get("selection_required"):
        static["state"] = "unselected"
    elif card.get("record"):
        static["state"] = "blocked" if card.get("issue") else "available"
        if card.get("impact"):
            static["impact"] = "Verified locally. Exact before and after values shown to user."
        if card.get("document"):
            static["draft"] = "Prepared locally for editing. Not submitted."
    return static


def lines(card):
    if card["category"] == "term":
        return [card["title"], card["meaning"], card["step"]]
    return [
        card["title"],
        " → ".join(card["route"]),
        card.get("issue") or card["condition"],
        card["effect"],
        card.get("summary", ""),
        *(f"{r['label']} · {r['before']} → {r['after']}" for r in card.get("impact", [])),
        card.get("document", ""),
    ]
