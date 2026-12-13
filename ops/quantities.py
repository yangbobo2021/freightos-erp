# SPDX-FileCopyrightText: 2026 yangbobo2021
from dataclasses import asdict, dataclass, replace
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from .boards.forms import count, number

DIMENSIONS = ("pieces", "weight", "volume")
FIELDS = (
    count("pieces", "件数|Pieces"),
    number("weight", "毛重 kg|Gross kg"),
    number("volume", "体积 m³|Volume m³"),
)


# Some non-container cargo moves by weight with a declared zero volume.
WEIGHT_ONLY_FIELDS = (*FIELDS[:2], replace(FIELDS[2], lo="0"))


def demand(test, reason):
    if not test:
        raise ValidationError(reason)


@dataclass(frozen=True)
class Amount:
    pieces: int = 0
    weight: Decimal = Decimal(0)
    volume: Decimal = Decimal(0)

    @classmethod
    def of(cls, obj):
        return cls(*(obj[k] if isinstance(obj, dict) else getattr(obj, k) for k in DIMENSIONS))

    @classmethod
    def from_payload(cls, row):
        return cls(row["pieces"], Decimal(row["weight"]), Decimal(row["volume"]))

    @classmethod
    def total(cls, rows):
        return sum((cls.of(r) for r in rows), cls())

    def __add__(self, other):
        return Amount(
            self.pieces + other.pieces, self.weight + other.weight, self.volume + other.volume
        )

    def __sub__(self, other):
        return Amount(
            self.pieces - other.pieces, self.weight - other.weight, self.volume - other.volume
        )

    def fits(self, limit):
        return all(getattr(self, k) <= getattr(limit, k) for k in DIMENSIONS)

    def split(self, part):
        demand(part.fits(self), "超过剩余件数、毛重或体积。")
        rest = self - part
        demand(
            not rest.pieces
            and not rest.weight
            and not rest.volume
            or rest.pieces
            and rest.weight
            and rest.volume,
            "最后一份应恰好分完本票件重体积，每份均需为正。",
        )
        return rest

    def data(self):
        return asdict(self)

    def payload(self):
        return {"pieces": self.pieces, "weight": str(self.weight), "volume": str(self.volume)}

    def show(self):
        return f"{self.pieces} pcs · {self.weight:.3f} kg · {self.volume:.3f} m³"
