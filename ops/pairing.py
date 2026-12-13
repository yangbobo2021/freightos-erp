# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One-to-one minimum cost reconciliation with a certificate of uniqueness.

Each sparse row maps allowable source ids to non-negative integer costs.
No fallback edge is invented. A missing complete assignment returns None.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Pairing:
    ids: tuple
    cost: int
    ambiguous: frozenset


def assign(rows):
    """Shortest augmenting paths using integer row and column prices."""
    free = object()
    columns = dict.fromkeys((key for r in rows for key in r), 0)
    if len(columns) < len(rows):
        return None
    prices = [0] * len(rows)
    owner = {}
    for idx in range(len(rows)):
        owner[free] = idx
        root = free
        active = set()
        slack = {}
        parent = {}
        while root in owner:
            active.add(root)
            row = owner[root]
            for key, weight in rows[row].items():
                if key in active:
                    continue
                reduced = weight - prices[row] - columns[key]
                if key not in slack or reduced < slack[key]:
                    slack[key] = reduced
                    parent[key] = root
            if not slack:
                return None
            root = min(slack, key=slack.get)
            delta = slack.pop(root)
            for key in active:
                prices[owner[key]] += delta
                if key is not free:
                    columns[key] -= delta
            for key in slack:
                slack[key] -= delta
        while root is not free:
            owner[root] = owner[parent[root]]
            root = parent[root]
    owner.pop(free, None)
    assigned = {i: c for c, i in owner.items()}
    keys = tuple(assigned[i] for i in range(len(rows)))
    total = sum(row[key] for row, key in zip(rows, keys, strict=True))
    return Pairing(keys, total, ties(rows, keys, prices, columns))


def reach(graph, start):
    seen = set()
    todo = list(start)
    while todo:
        key = todo.pop()
        if key not in seen:
            seen.add(key)
            todo.extend(graph.get(key, ()))
    return seen


def ties(rows, keys, prices, columns):
    """A second optimum exchanges tight edges in a cycle or a zero-price path.

    Each directed arc replaces a chosen column with an alternative of zero
    reduced cost for that same row. An open path must release a zero-price
    column and end at an unused column. Mark exactly the affected rows.
    """
    forward = {}
    reverse = {}
    for i, c in enumerate(keys):
        for alt, cost in rows[i].items():
            if c != alt and cost == prices[i] + columns[alt]:
                forward.setdefault(c, []).append(alt)
                reverse.setdefault(alt, []).append(c)
    if not forward:
        return frozenset()
    terminals = set(columns).difference(keys)
    zero = {c for c in keys if not columns[c]}
    path = reach(forward, zero) & reach(reverse, terminals)
    return frozenset(
        i
        for i, c in enumerate(keys)
        if c in path or (c in reverse and c in reach(forward, forward.get(c, ())))
    )
