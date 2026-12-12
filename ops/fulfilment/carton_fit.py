# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Constructive 3D packing of rectangular units with independent weight and volume limits.

Each placement is a solid rectangular grid. Guillotine cuts leave disjoint
rectangular voids, with the upper void supported by the entire grid below it.
No fit is claimed for voids spanning unrelated supports.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from itertools import permutations
from math import prod

from ..boards.freight import amount_text as num

CUBE = Decimal(10**9)
STRATEGIES = {
    "compact": "减少包装体积|Compact",
    "count": "减少箱数|Fewer boxes",
    "separate": "分商品装箱|Separate products",
}


def rotations(rule):
    if rule.rotation == "fixed":
        return [rule.size]
    if rule.rotation == "upright":
        x, y, z = rule.size
        return sorted({(x, y, z), (y, x, z)})
    return sorted(set(permutations(rule.size)))


@dataclass(frozen=True)
class Block:
    at: tuple
    size: tuple
    layer: bool = False


@dataclass(frozen=True)
class Item:
    id: int
    rule: object
    qty: Decimal
    lot: str

    @property
    def kg(self):
        return self.rule.product.weight * self.rule.content

    @property
    def cube(self):
        return max(
            self.rule.product.volume * self.rule.content, Decimal(prod(self.rule.size)) / CUBE
        )


def grid(room, unit, bound, stack):
    nx, ny, nz = [a // b for a, b in zip(room, unit, strict=True)]
    if not stack:
        nz = min(1, nz)
    if not nx * ny * nz or not bound:
        return None
    # Keep large regular runs compact without enumerating individual items.
    if nx * ny * nz <= bound:
        return nx, ny, nz
    fits = []
    for seq in permutations(range(3)):
        counts = [1, 1, 1]
        for i in seq:
            counts[i] = min((nx, ny, nz)[i], bound // prod(counts))
        fits.append(tuple(counts))
    return max(fits, key=lambda g: (prod(g), -g[-1], g[0]))


def partition(room, used, stack):
    x, y, z = room.at
    a, b, h = room.size
    i, j, k = used
    result = []
    if i < a:
        result.append(Block((x + i, y, z), (a - i, b, h), room.layer))
    if j < b:
        result.append(Block((x, y + j, z), (i, b - j, h), room.layer))
    if k < h and stack:
        result.append(Block((x, y, z + k), (i, j, h - k), True))
    return result


@dataclass
class Packed:
    box: object
    blocks: list = field(default_factory=list)
    contents: dict = field(default_factory=dict)
    products: set = field(default_factory=set)
    weight: Decimal = Decimal(0)
    cube: Decimal = Decimal(0)
    group: str = ""

    def __post_init__(self):
        self.blocks = [Block((0, 0, 0), self.box.size)]
        self.weight = self.box.tare

    def candidate(self, item, n, strategy):
        rule = item.rule
        if self.products and (
            self.group != rule.group
            or (
                (strategy == "separate" or not self.box.mixed)
                and rule.product_id not in self.products
            )
        ):
            return None
        bound = min(
            n,
            int((self.box.limit - self.weight) // item.kg),
            int((Decimal(prod(self.box.size)) / CUBE - self.cube) // item.cube),
        )
        if bound < 1:
            return None
        best = None
        for i, room in enumerate(self.blocks):
            if room.layer and not rule.stack:
                continue
            for size in rotations(rule):
                count = grid(room.size, size, bound, rule.stack)
                if count:
                    # More units, then a tighter void, then a lower layer.
                    score = (prod(count), -prod(room.size), -room.at[2], -count[2] * size[2])
                    if best is None or score > best[0]:
                        best = score, i, count, size
        return best

    def add(self, item, candidate):
        _, i, grid_size, unit = candidate
        rule = item.rule
        n = prod(grid_size)
        room = self.blocks.pop(i)
        used = tuple(x * y for x, y in zip(grid_size, unit, strict=True))
        self.blocks.extend(partition(room, used, rule.stack))
        self.products.add(rule.product_id)
        self.group = rule.group
        self.weight += item.kg * n
        self.cube += item.cube * n
        row = self.contents.setdefault(
            item.id,
            dict(
                scan=item.id,
                sku=rule.product.sku,
                rule=rule.pk,
                lot=item.lot,
                quantity="0",
                blocks=[],
            ),
        )
        row["quantity"] = num(Decimal(row["quantity"]) + n * rule.content)
        row["blocks"].append(dict(at=list(room.at), unit=list(unit), grid=list(grid_size)))
        return n

    def serialize(self):
        return dict(
            box=self.box.pk,
            code=self.box.code,
            inner=list(self.box.size),
            outer=list(self.box.outer),
            gross=num(self.weight),
            volume=num(Decimal(prod(self.box.outer)) / CUBE),
            used=num(self.cube),
            limit=num(self.box.limit),
            items=list(self.contents.values()),
        )


def fit(items, boxes, strategy, cap=500):
    packed = []
    issues = []
    order = sorted(items, key=lambda x: (x.rule.group, -max(x.rule.size), -x.cube, -x.kg, x.id))
    for item in order:
        if item.qty % item.rule.content:
            issues.append((item.rule.product.sku, "unit"))
            continue
        remaining = int(item.qty // item.rule.content)
        while remaining:
            best = None
            for carton in packed:
                proposal = carton.candidate(item, remaining, strategy)
                if proposal and (best is None or proposal[0] > best[0]):
                    best = proposal[0], carton, proposal
            if best is None:
                if len(packed) >= cap:
                    return packed, [(item.rule.product.sku, "limit")]
                for box in boxes:
                    carton = Packed(box)
                    proposal = carton.candidate(item, remaining, strategy)
                    if proposal:
                        n = proposal[0][0]
                        cube = prod(box.outer)
                        score = (
                            (n, -cube, -box.tare)
                            if strategy == "count"
                            else (Decimal(n) / cube, n, -box.tare)
                        )
                        if best is None or score > best[0]:
                            best = score, carton, proposal
                if best is None:
                    issues.append((item.rule.product.sku, "size"))
                    break
                packed.append(best[1])
            _, carton, candidate = best
            remaining -= carton.add(item, candidate)
    return packed, issues
