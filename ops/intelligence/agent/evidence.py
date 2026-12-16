# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve declarative UI paths and facts under today's grants; never trust a model URL."""

from ...access import Conflict
from ...foundation.fingerprints import digest
from . import records


def inspect(ctx, key, prepare):
    card = ctx.catalog.card(key)
    path = ctx.catalog.paths.get(key)
    if not path or not path.inspect:
        return card
    selected = records.chosen(ctx, path.subject)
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
    if previous and previous != current:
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
    if card.get("selection_required"):
        static["state"] = "unselected"
    elif card.get("record"):
        static["state"] = "blocked" if card.get("issue") else "available"
    return static


def lines(card):
    if card["category"] == "term":
        return [card["title"], card["meaning"], card["step"]]
    return [
        card["title"],
        " → ".join(card["route"]),
        card.get("issue") or card["condition"],
        card["effect"],
        card.get("document", ""),
    ]
