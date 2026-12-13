# SPDX-FileCopyrightText: 2026 yangbobo2021
"""One normalization contract for declared and extracted cargo rows."""

from decimal import ROUND_HALF_UP, Decimal, localcontext

from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from ..localization import message as localized
from ..models import CargoLine
from ..movement import Category
from ..regions import COUNTRY_CODES
from .headings import DIMENSIONS as DIM
from .headings import MAX_ROWS as MAX_LINES

COLUMNS = dict(
    unit="单元序号",
    goods="品名",
    sku="货号",
    category="货类代码",
    country="原产国代码",
    package_type="包装类型",
    packages="件数",
    weight="毛重公斤",
    net="净重公斤",
    volume="体积立方米",
    length_cm="单件长厘米",
    width_cm="单件宽厘米",
    height_cm="单件高厘米",
    lot="批次",
    serial="序列号",
    marks="唛头",
    temp_min="温度下限",
    temp_max="温度上限",
)
MANDATORY = {"unit", "goods", "country", "package_type", "packages", "weight"}
MASS = Decimal("0.001")


class Line(s.ModelSerializer):
    net = s.DecimalField(max_digits=13, decimal_places=3, min_value=MASS, required=False)
    unit = s.IntegerField(min_value=1, max_value=999)
    marks = s.CharField(max_length=110, allow_blank=True, required=False)
    volume = s.DecimalField(max_digits=11, decimal_places=3, min_value=0, required=False)
    packages = s.IntegerField(min_value=1, max_value=2147483647)

    class Meta:
        model = CargoLine
        fields = tuple(COLUMNS)
        validators = []

    def validate(self, attrs):
        job = self.context["job"]
        ensure(attrs["unit"] <= job.quantity, "单元序号应在本票计划数量内。")
        ensure(attrs["country"] in COUNTRY_CODES, "请使用两位原产地国家或地区代码。")
        ensure(attrs.get("net", 0) <= attrs["weight"], "净重不能大于毛重。")
        low = attrs.get("temp_min")
        high = attrs.get("temp_max")
        if low is not None or high is not None or attrs["category"] == Category.COLD:
            ensure(low is not None and high is not None and low <= high, "请核实温度上下限。")
        dims = [attrs.get(k) for k in DIM]
        if any(dims):
            ensure(all(dims), "请完整填写每件的长、宽、高。")
            with localcontext() as ctx:
                ctx.prec = 50
                cube = (
                    dims[0] * dims[1] * dims[2] * attrs["packages"] / Decimal(1000000)
                ).quantize(MASS, rounding=ROUND_HALF_UP)
                ensure(cube < Decimal(10) ** 8, "体积超出范围。")
                if "volume" in attrs:
                    ensure(cube == attrs["volume"], "给出的体积与尺寸计算结果不一致。")
                attrs["volume"] = cube
        else:
            ensure(attrs.get("volume") is not None, "请填写总体积或完整单件尺寸。")
        return attrs


def normalized(job, rows, *, numbers=None):
    ensure(isinstance(rows, list) and 1 <= len(rows) <= MAX_LINES, "每份装箱单应有 1 至 250 行。")
    lines = []
    serials = set()
    start = 1
    for idx, raw in enumerate(rows, 1):
        i = numbers[idx - 1] if numbers else idx
        ensure(
            isinstance(raw, dict) and not set(raw) - COLUMNS.keys(),
            localized("第 {0} 行含不支持的列。", i),
        )
        values = {k: v for k, v in raw.items() if v not in (None, "")}
        values.setdefault("category", job.category)
        if isinstance(values.get("country"), str):
            values["country"] = values["country"].strip().upper()
        form = Line(data=values, context={"job": job})
        if not form.is_valid():
            raise ValidationError({f"第 {i} 行": form.errors})
        line = {k: v for k, v in form.data.items() if v not in (None, "")}
        serial = line.get("serial")
        if serial:
            ensure(serial.casefold() not in serials, localized("第 {0} 行序列号重复。", i))
            serials.add(serial.casefold())
        end = start + line["packages"] - 1
        ensure(end <= 2147483647, "请核实总件数。")
        lines.append(dict(**line, first=start, last=end))
        start = end + 1
    return lines


def inputs(rows):
    return [{k: v for k, v in row.items() if k in COLUMNS} for row in rows]


def total(rows):
    def amount(key):
        return format(sum(Decimal(r[key]) for r in rows), ".3f")

    return dict(
        packages=sum(r["packages"] for r in rows),
        weight=amount("weight"),
        net=amount("net") if all("net" in r for r in rows) else None,
        volume=amount("volume"),
    )
