# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Conserve each supplier line, including tax, down to a single currency unit."""

from collections import defaultdict
from decimal import Decimal
from types import SimpleNamespace

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import Conflict
from ..foundation.fingerprints import digest
from ..localization import message as localized
from ..money import distribute, formatted, require_amount
from ..movement import Basis
from ..pricing import quantity
from .scope import Pool, measures, overview, population

BASES = ("estimate", "pieces", "weight", "volume", "chargeable", "wm", "equal", "manual")


class Part(serializers.Serializer):
    charge = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    amount = serializers.DecimalField(
        max_digits=17, decimal_places=3, min_value=Decimal("0.001"), required=False
    )
    tax = serializers.DecimalField(
        max_digits=17, decimal_places=3, min_value=Decimal("0"), required=False
    )


class Decision(serializers.Serializer):
    consol = serializers.CharField(max_length=48)
    snapshot = serializers.CharField(max_length=64)
    basis = serializers.ChoiceField(choices=BASES)
    picks = Part(many=True, min_length=2, max_length=100)
    divisor = serializers.IntegerField(min_value=1, max_value=1000000, required=False)
    increment = serializers.DecimalField(
        max_digits=7, decimal_places=3, min_value=Decimal("0.001"), required=False
    )

    def validate(self, d):
        per_weight = d["basis"] == "chargeable"
        units = per_weight or d["basis"] == "wm"
        if per_weight != ("divisor" in d) or units != ("increment" in d):
            raise ValidationError("请核对所选计费方法的折重除数和进位。")
        keys = {"charge", "amount", "tax"} if d["basis"] == "manual" else {"charge"}
        if any(set(p) != keys for p in d["picks"]):
            raise ValidationError("仅手工分摊应逐票填写金额和内含税。")
        if len({p["charge"] for p in d["picks"]}) != len(d["picks"]):
            raise ValidationError("同一原件行不能重复选择一笔预估。")
        return d


class Confirmed(Decision):
    proof = serializers.CharField(max_length=64)
    checked = serializers.BooleanField()

    def to_internal_value(self, data):
        if not isinstance(data, dict) or data.get("checked") is not True:
            raise ValidationError("请确认已核对原件行、分摊范围及逐票金额。")
        return super().to_internal_value(data)


class Query(serializers.Serializer):
    line = serializers.IntegerField(min_value=1, max_value=100)
    consol = serializers.CharField(max_length=48, required=False)
    selection = Decision(required=False)


def preview(req, packet, doc):
    query = Query(data=req.data)
    query.is_valid(raise_exception=True)
    d = query.validated_data
    pool = Pool(req, packet, doc)
    if "selection" in d:
        return allocate(pool, d["line"], d["selection"])
    if not d.get("consol"):
        raise ValidationError("请填写本机构唯一的集运编号或主单号。")
    return pool.details(d["line"], d["consol"])


def weight(row, option, d):
    basis = d["basis"]
    if basis == "estimate":
        return Decimal(option["estimate"])
    if basis == "equal":
        return Decimal(1)
    metrics = row["measures"]
    if basis in ("chargeable", "wm"):
        if (
            metrics["weight"]
            and metrics["volume"]
            and Decimal(metrics["weight"]) > 0
            and Decimal(metrics["volume"]) > 0
        ):
            return quantity(
                SimpleNamespace(
                    basis=Basis(basis),
                    weight=Decimal(metrics["weight"]),
                    volume=Decimal(metrics["volume"]),
                    divisor=d.get("divisor"),
                    increment=d["increment"],
                )
            )
    elif metrics[basis] and Decimal(metrics[basis]) > 0:
        return Decimal(metrics[basis])
    raise ValidationError(
        localized("{0} 缺少所选分摊方法需要的正数计量，请核实件重或体积。", row["number"])
    )


def breakdown(rows, line, d, code):
    gross, tax = Decimal(line["amount"]), Decimal(line["tax"])
    if d["basis"] == "manual":
        weights = [None] * len(rows)
        amounts = [require_amount(p["amount"], code) for _, _, p in rows]
        taxes = [require_amount(p["tax"], code, positive=False) for _, _, p in rows]
        if sum(amounts) != gross or sum(taxes) != tax:
            raise ValidationError("逐票分摊合计须分别等于原件行含税金额和内含税。")
    else:
        weights = [weight(r, c, d) for r, c, _ in rows]
        amounts = distribute(gross, weights, code)
        if not all(amounts):
            raise ValidationError("分摊后有费用不足最小货币单位，请调整范围或核实逐票金额。")
        # Pro-rate the included tax on the apportioned (rounded) gross:
        # it can never exceed the gross on a small line.
        taxes = distribute(tax, amounts, code)
    if any(t > a for a, t in zip(amounts, taxes, strict=True)):
        raise ValidationError("每项分摊税额均不得超过该项的含税金额。")
    if sum(amounts) != gross or sum(taxes) != tax:
        raise Conflict()
    parts = []
    for (row, c, _), w, a, t in zip(rows, weights, amounts, taxes, strict=True):
        parts.append(
            dict(
                shipment=row["id"],
                job=row["number"],
                house=row["house"],
                customer=row["customer"],
                charge=c["id"],
                version=c["version"],
                number=c["number"],
                item=c["item"],
                estimate=c["estimate"],
                measures=row["measures"],
                factor=format(w, "f") if w is not None else "",
                amount=formatted(a, code),
                tax=formatted(t, code),
                net=formatted(a - t, code),
                variance=formatted(a - Decimal(c["estimate"]), code),
                suggested=row["suggested"] == c["id"],
            )
        )
    return parts


def allocate(pool, index, d):
    scope = pool.current(index, d)
    group = scope["group"]
    if (
        d["basis"] == "chargeable"
        and group["mode"] != "air"
        or d["basis"] == "wm"
        and group["mode"] != "ocean"
    ):
        raise ValidationError("计费重量仅用于空运，计费吨仅用于海运。")
    picks = {p["charge"]: p for p in d["picks"]}
    rows = []
    for r in scope["jobs"]:
        selected = [c for c in r["options"] if c["id"] in picks]
        if len(selected) > 1:
            raise ValidationError("同一原件行在每票业务中只可分给一项预估。")
        if selected:
            c = selected[0]
            rows.append((r, c, picks[c["id"]]))
    if len(rows) != len(picks):
        raise ValidationError("所选费用不属于当前集运或不符合分摊条件。")
    if len({c["party_id"] for _, c, _ in rows if c["party_id"]}) > 1:
        raise ValidationError("同名单位的资料编号不同，请逐一核对并分别组单。")
    code = scope["currency"]
    line = scope["source"]
    parts = breakdown(rows, line, d, code)
    total = sum(Decimal(p["estimate"]) for p in parts)
    chosen = {r["id"] for r, _, _ in rows}
    answer = dict(
        line=index,
        group=group,
        basis=d["basis"],
        currency=code,
        source=line,
        anchor=scope["anchor"],
        history=scope["history"],
        snapshot=scope["snapshot"],
        omitted=[
            dict(id=j["id"], number=j["number"], house=j["house"], reason=j["reason"])
            for j in scope["jobs"]
            if j["id"] not in chosen
        ],
        estimate=formatted(total, code),
        variance=formatted(Decimal(line["amount"]) - total, code),
        net=formatted(Decimal(line["amount"]) - Decimal(line["tax"]), code),
        parts=parts,
    )
    if "divisor" in d:
        answer["divisor"] = d["divisor"]
    if "increment" in d:
        answer["increment"] = format(d["increment"], "f")
    return dict(answer, proof=digest(answer))


def confirm(pool, index, d):
    answer = allocate(pool, index, d)
    if d["proof"] != answer["proof"]:
        raise Conflict("分摊方案有变化，请逐票重新核算。")
    return answer


def verify_review(b, records):
    """Charge locks and document references are checked by the ordinary bill review."""
    linked = getattr(b, "supplier_link", None)
    if not linked:
        return
    rows = {r.charge_id: r for r in records}
    allocated = [item["allocation"] for item in linked.assignments if "allocation" in item]
    if not allocated:
        return
    groups = defaultdict(set)
    current = population(b.workspace_id, groups={a["group"]["id"] for a in allocated})
    for key, job_id in current.values_list("consol_id", "id"):
        groups[key].add(job_id)
    for a in allocated:
        for p in a["parts"]:
            row = rows.get(p["charge"])
            job = row.charge.shipment if row else None
            if (
                not job
                or job.pk != p["shipment"]
                or job.consol_id != a["group"]["id"]
                or overview(job.consol) != a["group"]
                or measures(job) != p["measures"]
            ):
                raise Conflict("分摊所依据的货量或集运已变化，请退回重新核对。")
        group_id = a["group"]["id"]
        if groups[group_id] != {p["shipment"] for p in a["parts"]} | {
            p["id"] for p in a["omitted"]
        }:
            raise Conflict("集运的单票范围已变化，请退回重新核对分摊。")
