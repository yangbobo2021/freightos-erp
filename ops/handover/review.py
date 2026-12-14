# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Receive a handover against the local customer directory and job file."""

import copy
from dataclasses import dataclass
from decimal import Decimal

from django.db import models
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import next_number
from ..boards.freight import ensure
from ..boards.sheets import message
from ..freight import verify_cargo
from ..localization import message as localized
from ..models import Customer, Shipment, Stage
from ..movement import REVIEWED, Direction
from ..transport import ShipmentSerializer
from .matches import prior_arrivals
from .models import ExchangeHouse
from .projection import MAX_HOUSES


class Selection(serializers.Serializer):
    position = serializers.IntegerField(min_value=1, max_value=MAX_HOUSES)
    customer = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    shipment = serializers.IntegerField(
        min_value=1, max_value=2**63 - 1, required=False, allow_null=True
    )
    shipper = serializers.CharField(max_length=180, allow_blank=True, required=False)
    consignee = serializers.CharField(max_length=180, allow_blank=True, required=False)


class Mapping(serializers.Serializer):
    direction = serializers.ChoiceField(choices=Direction)
    rows = Selection(many=True, allow_empty=False, max_length=MAX_HOUSES)
    method = serializers.ChoiceField(choices=["jobs", "air", "ocean"], default="jobs")


@dataclass
class Decision:
    summary: dict
    facts: dict
    source: ExchangeHouse
    party: Customer
    job: Shipment | None
    form: ShipmentSerializer | None


def local_values(h, route, d, j):
    attrs = {
        **route,
        **{k: h[k] for k in ("goods", "category", "equipment", "quantity", "hbl", "direct")},
        "packages": h["pieces"],
        "weight": Decimal(h["weight"]),
        "volume": Decimal(h["volume"]),
    }
    for k in ("shipper", "consignee"):
        incoming = h.get(k)
        local = d.get(k)
        ensure(not (incoming and local and local != incoming), "不得替换交接中列明的收发货人。")
        attrs[k] = incoming or local or (getattr(j, k) if j else "")
        ensure(attrs[k], "请在本地核实收发货人。")
    if h.get("reference"):
        attrs["reference"] = h["reference"]
    if not attrs["hbl"]:
        del attrs["hbl"]
    return attrs


def decide(req, x, source, h, d, route, prior):
    w = req.workspace
    customer = Customer.objects.filter(
        workspace=w, pk=d["customer"], active=True, duplicate_of=None
    ).first()
    ensure(customer and "customer" in customer.relations, "请选择本公司的在用客户。")
    jobs = (
        Shipment.objects.filter(workspace=w)
        .select_related("customer")
        .prefetch_related("cargo_lines")
    )
    matched = d.get("shipment")
    if prior:
        ensure(prior == matched, "更正版本必须对照原接收单票。")
    j = jobs.filter(pk=matched).first() if matched else None
    ensure(not matched or j, "请使用本公司的单票。")
    if h["hbl"] and not prior:
        ensure(
            not jobs.filter(hbl=h["hbl"]).exclude(pk=matched).exists(),
            "分单号已有记录，请核对并关联该单。",
        )
    attrs = local_values(h, route, d, j)
    if j:
        ensure(
            j.customer_id == customer.pk and j.stage != Stage.CANCELLED, "委托方不符或单票已取消。"
        )
        ensure(
            not ExchangeHouse.objects.filter(arrival=j, transfer__workspace=x.workspace)
            .exclude(source=source.source)
            .exists(),
            "该单票已接收同一发件机构的其他业务。",
        )
    else:
        ensure(h["category"] not in REVIEWED, "请先建立本地单票并完成专项货物核验，再关联接收。")
    fields = {}
    differences = {}
    form = None
    overlaps = []
    if not j:
        similar = jobs.filter(customer=customer, **route).exclude(stage=Stage.CANCELLED)
        condition = models.Q(
            weight=attrs["weight"], volume=attrs["volume"], packages=attrs["packages"]
        )
        if attrs.get("reference"):
            condition |= models.Q(reference=attrs["reference"])
        overlaps = list(
            similar.filter(condition).order_by("-pk").values_list("number", flat=True)[:10]
        )
        fields = {**attrs, "customer": customer.pk}
        action = "create"
    else:
        for key, value in attrs.items():
            current = getattr(j, key)
            if current == value:
                continue
            if not prior and not j.consol_id and j.stage == Stage.DRAFT and current in (None, ""):
                fields[key] = value
            else:
                differences[key] = [str(current) if current is not None else "", str(value)]
        ensure(
            prior or not differences, localized("与原单不符，请先核对 {0}", ", ".join(differences))
        )
        action = "compare" if prior else "complete" if fields else "link"
    if fields:
        form = ShipmentSerializer(j, data=fields, partial=bool(j), context={"request": req})
        form.is_valid(raise_exception=True)
    if j and not prior:
        projected = copy.copy(j)
        if form:
            for k, v in form.validated_data.items():
                setattr(projected, k, v)
        verify_cargo(projected)
    summary = {
        "position": source.position,
        "source": h["number"],
        "job": j.number if j else "",
        "customer": customer.name,
        "customer_code": customer.number,
        "action": action,
        "adds": sorted(fields) if j else [],
        "overlaps": overlaps,
        "differences": differences,
        "shipper": attrs["shipper"],
        "consignee": attrs["consignee"],
    }
    facts = {
        "summary": summary,
        "customer": [customer.pk, customer.version],
        "job": [j.pk, j.version, sorted([[c.pk, c.version] for c in j.cargo_lines.all()])]
        if j
        else None,
    }
    return Decision(summary, facts, source, customer, j, form)


def review(req, x):
    form = Mapping(data=req.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    selected = {r["position"]: r for r in d["rows"]}
    ensure(
        len(d["rows"]) == x.size and set(selected) == set(range(1, x.size + 1)),
        "请逐行核对全部分单，不得重复。",
    )
    jobs = [r["shipment"] for r in d["rows"] if r.get("shipment")]
    ensure(len(jobs) == len(set(jobs)), "同一单票不能重复使用。")
    earlier = prior_arrivals(req.workspace, x)
    route = {**x.payload["lane"], "direction": d["direction"]}
    result = []
    problems = {}
    for source, h in zip(x.houses.order_by("position"), x.payload["houses"], strict=True):
        try:
            result.append(
                decide(
                    req,
                    x,
                    source,
                    h,
                    selected[source.position],
                    route,
                    earlier.get(source.source_id),
                )
            )
        except ValidationError as exc:
            problems[f"第 {source.position} 行"] = message(exc.detail)
    if problems:
        raise ValidationError(problems)
    return d, result


def accept_jobs(req, x, rows):
    from ..brokerage.service import on_job
    from ..dispatches.service import job_changed
    from ..workflow import trigger

    jobs = []
    for r in rows:
        form = r.form
        j = r.job
        if not j:
            j = form.save(
                workspace=req.workspace, number=next_number(req.workspace, "S"), owner=req.member
            )
            trigger(req, j, timezone.localdate())
        elif form:
            j = form.save(version=j.version + 1)
            on_job(req, j)
            from ..dossiers.declaration import on_job as declaration_change

            declaration_change(req, j)
            job_changed(req, j)
        jobs.append(j)
    return jobs
