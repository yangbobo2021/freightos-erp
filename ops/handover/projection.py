# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build the recipient payload from an allowlist, separate from source-side evidence."""

from django.db import models
from django.shortcuts import get_object_or_404
from rest_framework import serializers

from ..access import Conflict
from ..boards.freight import canonical_digest, ensure
from ..freight import verify_cargo
from ..localization import message as localized
from ..models import Consol, Shipment, Stage
from .authority import OPTIONS, links, require_active
from .models import ExchangeHouse, OfficeTransfer

MAX_HOUSES = 300
LANE = ("mode", "origin", "destination", "direction")


class Draft(serializers.Serializer):
    link = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    kind = serializers.ChoiceField(choices=["shipment", "consol"])
    source = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    fields = serializers.ListField(
        child=serializers.ChoiceField(choices=OPTIONS), max_length=len(OPTIONS), default=list
    )
    packs = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=2**63 - 1),
        max_length=100,
        default=list,
    )
    previous = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)


def house(job, fields):
    ensure(job.stage not in (Stage.CANCELLED, Stage.CLOSED), "不能发送已取消或已结案的单票。")
    ensure(job.customer.active and not job.customer.duplicate_of_id, "请核实委托方是否有效。")
    ensure(
        job.goods and job.packages and job.weight and job.volume is not None,
        localized("{0} 请补全品名、件数、毛重和体积。", job.number),
    )
    verify_cargo(job)
    row = {
        "number": job.number,
        "hbl": job.hbl,
        "direct": job.direct,
        "category": job.category,
        "equipment": job.equipment,
        "quantity": job.quantity,
        "goods": job.goods,
        "pieces": job.packages,
        "weight": str(job.weight),
        "volume": str(job.volume),
    }
    if "parties" in fields:
        ensure(job.shipper and job.consignee, localized("{0} 请补齐收发货人名称。", job.number))
        row.update(shipper=job.shipper, consignee=job.consignee)
    if "references" in fields:
        row["reference"] = job.reference
    return row


def shared_master(c, jobs):
    ensure(c and c.mbl, "请先确认主单号及集运计划，或取消共享主单。")
    return {
        "mbl": c.mbl,
        "carrier": c.carrier,
        "vessel": c.vessel,
        "voyage": c.voyage,
        "etd": c.etd.isoformat(),
        "eta": c.eta.isoformat(),
    }


def load_source(w, kind, pk):
    base = (
        Shipment.objects.filter(workspace=w)
        .select_related("customer", "consol")
        .prefetch_related("cargo_lines")
    )
    if kind == "consol":
        record = get_object_or_404(Consol, workspace=w, pk=pk)
        jobs = list(
            base.filter(consol=record)
            .exclude(stage=Stage.CANCELLED)
            .order_by("pk")[: MAX_HOUSES + 1]
        )
        ensure(0 < len(jobs) <= MAX_HOUSES, "请确认集运下有 1 至 300 票未取消的业务。")
        return record, record, jobs
    job = get_object_or_404(base, pk=pk)
    return job, job.consol, [job]


def build(w, link, kind, source, fields, packs):
    record, consol, jobs = load_source(w, kind, source)
    require_active(link, record.mode, fields)
    ensure(("documents" in fields) == bool(packs), "请明确勾选文件授权和实际交付批次。")
    lane = {k: getattr(record, k) for k in LANE}
    ensure(
        all(all(getattr(j, k) == v for k, v in lane.items()) for j in jobs), "集运路线和单票不符。"
    )
    ensure(not consol or consol.workspace_id == w.pk, "无效集运。")
    ensure(all(j.customer.workspace_id == w.pk for j in jobs), "无效委托方。")
    rows = [house(j, fields) for j in jobs]
    payload = {
        "kind": kind,
        "reference": record.number,
        "lane": lane,
        "fields": sorted(fields),
        "houses": rows,
        "from": link.opened["office"],
        "to": link.received["office"],
    }
    if "master" in fields:
        payload["master"] = shared_master(consol, jobs)
        if record.mode == "air":
            from .air import confirmed

            if plan := confirmed(consol, jobs):
                payload["master"]["air"] = plan
        if record.mode == "ocean" and "parties" in fields:
            from .ocean import confirmed as ocean

            if schedule := ocean(consol, jobs):
                payload["master"]["ocean"] = schedule
    basis = {
        "link": [link.pk, link.version],
        "master": [consol.pk, consol.version] if consol else None,
        "jobs": [
            [
                j.pk,
                j.version,
                j.customer_id,
                j.customer.version,
                sorted([[v.pk, v.version] for v in j.cargo_lines.all()]),
            ]
            for j in jobs
        ],
    }
    if packs:
        from .files import files

        basis["packs"], payload["documents"] = files(link, jobs, packs)
    return record, jobs, payload, basis


def predecessor(w, link, kind, source, previous, jobs):
    prior = None
    if previous:
        prior = get_object_or_404(
            OfficeTransfer.objects.select_for_update(),
            workspace=w,
            pk=previous,
            link__destination_id=link.destination_id,
        )
        if not prior.current or getattr(prior, kind + "_id") != source or not prior.released:
            raise Conflict("请基于同一来源的最新发布版本进行更正。")
        if set(prior.houses.values_list("source_id", flat=True)) != {j.pk for j in jobs}:
            raise Conflict("交接范围有变，请先核对增减的单票。")
    return prior


def check_overlap(link, jobs, previous, ignore=None):
    active = ExchangeHouse.objects.filter(
        transfer__workspace=link.workspace,
        transfer__link__destination_id=link.destination_id,
        source__in=jobs,
    ).filter(
        models.Q(transfer__state="draft")
        | models.Q(transfer__current=True, transfer__state__in=["sent", "accepted"])
    )
    if previous:
        active = active.exclude(transfer=previous)
    if ignore:
        active = active.exclude(transfer=ignore)
    if active.exists():
        raise Conflict("同一收件机构已有重叠交接。请处理草稿或从原版本更正。")


def digest(x):
    return canonical_digest(x.number, x.revision, x.payload)


def validated(request):
    form = Draft(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    ensure(len(d["fields"]) == len(set(d["fields"])), "请勿重复选择共享字段。")
    w = request.workspace
    link = get_object_or_404(links(True), workspace=w, pk=d["link"])
    args = (w, link, d["kind"], d["source"])
    record, jobs, payload, basis = build(*args, d["fields"], d["packs"])
    previous = predecessor(*args, d.get("previous"), jobs)
    basis["previous"] = previous.version if previous else None
    check_overlap(link, jobs, previous)
    return link, record, jobs, payload, basis, previous


def verify(x):
    kind = x.payload["kind"]
    args = (x.workspace, x.link, kind, getattr(x, kind + "_id"))
    record, jobs, payload, basis = build(
        *args, x.payload["fields"], [p["id"] for p in x.basis.get("packs", [])]
    )
    previous = predecessor(*args, x.previous_id, jobs)
    basis["previous"] = previous.version if previous else None
    check_overlap(x.link, jobs, previous, ignore=x)
    if (
        x.digest != digest(x)
        or x.payload != payload
        or x.basis != basis
        or list(x.houses.order_by("position").values_list("source_id", flat=True))
        != [j.pk for j in jobs]
    ):
        raise Conflict("来源资料或交接内容已有变化，请撤稿并重新准备。")
