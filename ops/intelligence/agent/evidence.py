# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve declarative UI paths and facts under today's grants; never trust a model URL."""

import re

from ...access import Conflict
from ...application.history import permitted
from ...foundation.fingerprints import digest
from . import records

NUMBER = re.compile(r"(?<![a-z0-9])([a-z]{1,5})(\d{7,20})(?![a-z0-9])", re.I | re.ASCII)
QUOTED = re.compile(r'「([^」\n]+)」|【([^】\n]+)】|“([^”\n]+)”|"([^"\n]+)"')


def system_result(catalog, row):
    """A draft, observation or action entry cannot carry a model-authored receipt.

    Both planning and verification use the same rule. A module's correspondence
    operation can show an action on a specific record without there being any
    evidence the user made contact. Keep instructions for unbound procedures.
    """
    if row["kind"] in ("prepare", "inspect"):
        return True
    for card in row["cards"]:
        if card.get("entry_only"):
            return True
        path = catalog.paths.get(card["key"])
        if card.get("record") and path and path.draft:
            return True
    return False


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


def inspect(ctx, key, prepare, source):
    card = ctx.catalog.card(key)
    path = ctx.catalog.paths.get(key)
    if not path or not path.inspect:
        return card
    selected = selection(ctx, path, source)
    if len(selected) != 1:
        card["selection_required"] = True
        if path.anchor:
            card["to"] += "?focus=" + path.anchor
        return card
    pk = selected[0]

    def read(now):
        return path.inspect(path, ctx.req, pk, now, ctx.en, prepare)

    observation = read(ctx.now)
    if not observation:
        card["selection_required"] = True
        return card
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
