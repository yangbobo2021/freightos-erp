# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Normalize all rows with the live rate serializer and evaluate the live freight formula."""

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .. import pricing
from ..commercial import RateSerializer
from ..localization import english, error_fields
from ..localization import message as localized
from ..models import Rate
from ..money import unit_text
from .books import digest, option
from .columns import PRIMARY, TIERS

CONDITIONS = (
    "origin",
    "destination",
    "carrier",
    "equipment",
    "mode",
    "direction",
    "category",
    "basis",
    "currency",
)
MONEY = {"buy", "sell", "minimum_buy", "minimum_sell"}


class Trial(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1, max_value=999, required=False)
    weight = serializers.DecimalField(
        max_digits=13, decimal_places=3, min_value=Decimal("0.001"), required=False
    )
    volume = serializers.DecimalField(
        max_digits=11, decimal_places=3, min_value=Decimal("0"), required=False
    )


def get_trial(request):
    data = option(request.data, "trial", {})
    if not isinstance(data, dict) or set(data) - {"quantity", "weight", "volume"}:
        raise ValidationError("请核实试算件数、毛重和体积。")
    form = Trial(data=data)
    if not form.is_valid():
        raise ValidationError(
            "试算件数为 1 至 999 的整数，毛重须为正数，体积不可为负，最多三位小数。"
        )
    return form.validated_data


def serial(obj):
    return {k: format(v, "f") if isinstance(v, Decimal) else v for k, v in obj.items()}


def snapshot(rate):
    fields = {}
    for key in (*PRIMARY, "breaks"):
        if key == "reference":
            continue
        value = getattr(rate, key)
        if key in MONEY:
            value = unit_text(value)
        elif isinstance(value, date):
            value = value.isoformat()
        elif isinstance(value, Decimal):
            value = format(value, ".3f")
        fields[key] = value
    return fields


def calculate(rate, trial):
    if not trial:
        return None
    if rate.basis == "unit" and not trial.get("quantity"):
        return {"missing": "quantity"}
    rate.quantity = trial.get("quantity")
    rate.weight = trial.get("weight")
    rate.volume = trial.get("volume")
    rate.precisions = {}
    rate.surcharges = []
    try:
        return pricing.breakdown(rate)[0]
    except ValidationError as error:
        return {"missing": next(iter(error.detail)) if isinstance(error.detail, dict) else "range"}


def field_error(details, schema=PRIMARY):
    parts = []
    for key, errors in error_fields(details).items():
        label = key if english() else schema.get(key, ("重量档" if key == "breaks" else key,))[0]
        value = errors[0] if isinstance(errors, list) else errors
        parts.append(f"{label} {value}")
    return " · ".join(parts)


def problem(tab, row, message):
    return {"sheet": tab + 1, "row": row, "message": str(message)}


def check_tiers(sheet, refs, errors):
    result = defaultdict(list)
    seen = set()
    for n, row in sheet.entries():
        ref = row.pop("reference", "").casefold()
        if not ref or refs[ref] != 1:
            errors.append(problem(1, n, localized("找不到唯一的主表价目编号。")))
            continue
        tiers = result[ref]
        if len(tiers) >= 40:
            if ref not in seen:
                errors.append(problem(1, n, localized("请提供不超过 40 档的重量价表。")))
                seen.add(ref)
            continue
        if "higher" not in row:
            errors.append(problem(1, n, localized("请明确该档是否允许进档。")))
            continue
        form = pricing.WeightBreak(data=row)
        if not form.is_valid():
            errors.append(problem(1, n, field_error(form.errors, TIERS)))
            continue
        if tiers and form.validated_data["threshold"] <= Decimal(tiers[-1][1]["threshold"]):
            errors.append(problem(1, n, localized("同一价目的起算公斤须按行递增。")))
            continue
        tiers.append((n, row))
    return result


def columns(row):
    tiers = defaultdict(dict)
    for key in list(row):
        if "@" in key:
            name, threshold = key.split("@")
            tiers[threshold][name] = row.pop(key)
    return [dict({"threshold": k, "higher": False}, **tiers[k]) for k in sorted(tiers, key=Decimal)]


def conditions(rate):
    return tuple(str(getattr(rate, k)).casefold() for k in CONDITIONS)


def issues(rate, trial, warnings, today):
    if rate.valid_until < today:
        warnings.append({"code": "expired"})
    if (
        rate.sell < rate.buy
        or rate.minimum_sell < rate.minimum_buy
        or any(Decimal(t["sell"]) < Decimal(t["buy"]) for t in rate.breaks)
    ):
        warnings.append({"code": "inverted"})
    if trial and "buy" in trial and Decimal(trial["sell"]) < Decimal(trial["buy"]):
        warnings.append({"code": "loss"})


def prepare(request, sheets, trial, errors, today):
    main = list(sheets[0].entries())
    refs = Counter(row.get("reference", "").casefold() for _, row in main)
    separate = len(sheets) == 2
    lookup = check_tiers(sheets[1], refs, errors) if separate else {}
    serializer = RateSerializer(context={"request": request, "sheet": True})
    results = []
    for n, row in main:
        ref = row.pop("reference", "")
        if len(ref) > 100 or (not ref and separate) or (ref and refs[ref.casefold()] != 1):
            errors.append(problem(0, n, localized("请提供唯一的价目编号，最多 100 个字符。")))
            continue
        warnings = []
        if "mode" not in row:
            warnings.append({"code": "default_mode"})
        if "basis" not in row:
            warnings.append({"code": "default_basis"})
        tiers = lookup.get(ref.casefold(), [])
        if separate:
            row["breaks"] = [v for _, v in tiers]
        else:
            row["breaks"] = columns(row)
            if any(v["higher"] is False for v in row["breaks"]):
                warnings.append({"code": "no_higher"})
        try:
            values = serializer.run_validation(row)
        except ValidationError as ex:
            errors.append(problem(0, n, field_error(ex.detail)))
            continue
        rate = Rate(**values)
        if not rate.buy or not rate.sell:
            errors.append(problem(0, n, localized("买价与卖价需大于零。")))
            continue
        cost = calculate(rate, trial)
        issues(rate, cost, warnings, today)
        details = dict(
            row=n,
            reference=ref,
            tiers=[i for i, _ in tiers],
            values=snapshot(rate),
            warnings=warnings,
            trial=cost,
        )
        results.append((rate, values, details))
    return results


def matches(request, prepared):
    by_terms = defaultdict(list)
    if prepared:
        terms = {conditions(rate) for rate, _, _ in prepared}
        existing = (
            Rate.objects.filter(
                agreement__isnull=True,
                workspace=request.workspace,
                origin__in={rate.origin for rate, _, _ in prepared},
                valid_from__lte=max(rate.valid_until for rate, _, _ in prepared),
                valid_until__gte=min(rate.valid_from for rate, _, _ in prepared),
            )
            .only(*CONDITIONS, "number", "version", "valid_from", "valid_until", "active")
            .order_by("pk")
        )
        for rate in existing.iterator():
            key = conditions(rate)
            if key in terms:
                by_terms[key].append(
                    (
                        rate.valid_from,
                        rate.valid_until,
                        dict(
                            id=rate.pk, version=rate.version, number=rate.number, active=rate.active
                        ),
                    )
                )
    return by_terms


def review(request, sheets):
    errors = []
    today = timezone.localdate()
    trial = get_trial(request)
    prepared = prepare(request, sheets, trial, errors, today)
    existing = matches(request, prepared)
    lines = []
    records = []
    for rate, attrs, line in prepared:
        n = line["row"]
        terms = conditions(rate)
        hits = []
        for start, end, ref in existing[terms]:
            if (start, end) == (rate.valid_from, rate.valid_until):
                errors.append(problem(0, n, localized("与现有数据或本文件早前记录重复。")))
                break
            if start <= rate.valid_until and rate.valid_from <= end:
                hits.append(ref)
        else:
            if hits:
                line["warnings"].append(
                    dict(code="overlap", examples=hits[:4], count=len(hits), digest=digest(hits))
                )
            lines.append(line)
            records.append((n, attrs))
            existing[terms].append((rate.valid_from, rate.valid_until, {"row": n}))
    return records, dict(
        count=len(sheets[0].data),
        invalid=len(errors),
        errors=sorted(errors, key=lambda x: (x["sheet"], x["row"])),
        trial=serial(trial),
        lines=lines,
        as_of=today.isoformat(),
        layout={"tabs": [s.layout() for s in sheets]},
    )
