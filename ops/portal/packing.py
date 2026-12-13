# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A customer's load plan is independent of actual stuffed or flown cargo."""

from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from ..access import Conflict, next_number, record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import ensure
from ..localization import message as localized
from ..models import CargoLine, Stage
from ..movement import Category
from ..records import text_input
from ..regions import COUNTRY_CODES
from ..sales.presentation import checksum
from .models import ClientLoad

SLUG = "packing-plans"
OPEN = ("submitted", "change")
RESERVED = (*OPEN, "accepted")
STATES = {
    "draft": "草稿|Draft",
    "submitted": "待核收|In review",
    "accepted": "已核收|Accepted",
    "change": "待补正|Correction needed",
    "void": "已终止|Discontinued",
    "withdrawn": "已撤回|Withdrawn",
}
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
DIM = ("length_cm", "width_cm", "height_cm")
MASS = Decimal("0.001")
MAX_LINES = 250
SCOPE = (
    "number",
    "mode",
    "direction",
    "origin",
    "destination",
    "equipment",
    "quantity",
    "category",
)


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


def normalized(job, rows):
    ensure(isinstance(rows, list) and 1 <= len(rows) <= MAX_LINES, "每份装箱单应有 1 至 250 行。")
    lines = []
    numbers = set()
    start = 1
    for i, raw in enumerate(rows, 1):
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
            ensure(serial.casefold() not in numbers, localized("第 {0} 行序列号重复。", i))
            numbers.add(serial.casefold())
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


def brief(job):
    return {
        **{k: getattr(job, k) for k in SCOPE},
        "reference": job.reference,
        "packages": job.packages,
        "weight": str(job.weight) if job.weight is not None else None,
        "volume": str(job.volume) if job.volume is not None else None,
        "house": job.hbl if not job.direct else "",
        "direct": job.consol.mbl if job.direct and job.consol_id else "",
    }


def differences(job, manifest):
    base = brief(job)
    differences = [k for k in SCOPE if base[k] != manifest["shipment"][k]]
    for k in ("packages", "weight", "volume"):
        n = base[k]
        if n is None and k == "volume":
            n = "0"
        if n is None or Decimal(n) != Decimal(manifest["totals"][k]):
            differences.append(k)
    return differences


def plan(req, job):
    ensure(job.stage in (Stage.DRAFT, Stage.BOOKED), "本票已离开计划阶段。")
    lines = normalized(job, req.data.get("lines"))
    groups = {}
    for row in lines:
        groups.setdefault(row["unit"], []).append(row)
    # Preserve the sender's order for serialisation and label ranges.
    summary = [dict(unit=k, **total(groups[k])) for k in sorted(groups)]
    result = dict(
        reference=text_input(req, "reference", 120),
        note=text_input(req, "note", 600, False),
        shipment=brief(job),
        lines=lines,
        groups=summary,
        totals=total(lines),
    )
    return dict(manifest=result, checksum=checksum(result), differences=differences(job, result))


def checked(r):
    if not r.revision:
        return None
    v = r.editions.get(revision=r.revision)
    if checksum(v.manifest) != v.checksum:
        raise Conflict("装箱单校验失败，请联系货代。")
    return v


def active(r, v):
    return bool(
        r
        and r.state == "accepted"
        and v
        and not v.revoked_at
        and r.shipment.stage != Stage.CANCELLED
        and v.approved.get("shipment") == brief(r.shipment)
        and (
            not v.approved.get("created")
            or v.approved["created"]
            == [
                list(row)
                for row in r.shipment.cargo_lines.filter(void_reason="")
                .order_by("id")
                .values_list("id", "version")
            ]
        )
    )


def ensure_available(job):
    ensure(job.stage in (Stage.DRAFT, Stage.BOOKED), "本票已离开计划阶段。")


def follow(req, r):
    link = route(SLUG, r.pk)
    resolve_action(req, link, SLUG, r.number + " · " + STATES[r.state].split("|")[0])
    if r.state in OPEN:
        request_action(
            req,
            link,
            SLUG,
            ("核收客户装箱单" if r.state == "submitted" else "跟进装箱补正") + " · " + r.number,
            r.shipment.number + " · " + r.shipment.origin + " → " + r.shipment.destination,
            owner=r.owner,
            shipment=r.shipment,
            due=timezone.localdate(),
        )


def save(req, job, r, action):
    ensure_available(job)
    ensure(not r or r.state in ("draft", "change", "void", "withdrawn"), "请等待处理或联系货代。")
    facts = plan(req, job)
    if req.data.get("checksum") != facts["checksum"]:
        raise Conflict("装箱资料有变化，请重新核对。")
    if not r:
        r = ClientLoad.objects.create(
            workspace=req.workspace,
            shipment=job,
            access=req.portal,
            number=next_number(req.workspace, "PL"),
        )
    if action == "save":
        revise(
            r,
            state="change" if r.state == "change" else "draft",
            draft=facts["manifest"],
            closing_note="",
        )
    else:
        if job.client_loads.filter(state__in=RESERVED).exclude(pk=r.pk).exists():
            raise Conflict("本票已有其他生效或待核的装载方案。")
        if r.state == "change" and checked(r).checksum == facts["checksum"] and not r.reopening:
            raise Conflict("请按补正要求更正后再交。")
        revise(
            r, revision=r.revision + 1, state="submitted", draft={}, closing_note="", reopening=""
        )
        r.editions.create(
            workspace=req.workspace,
            revision=r.revision,
            manifest=facts["manifest"],
            checksum=facts["checksum"],
        )
        follow(req, r)
    record_event(
        req,
        r,
        "packing_" + action,
        access=r.access_id,
        revision=r.revision,
        digest=facts["checksum"],
    )
    return r


def end(req, r, kind, reason):
    ensure(r and r.state in OPEN, "此方案已办理。")
    if r.state == "submitted":
        v = checked(r)
        revise(
            v,
            result=kind,
            answer=reason,
            processed=timezone.now(),
            reviewer=getattr(req, "member", None),
        )
    revise(r, state=kind, closing_note=reason, draft={}, reopening="")
    record_event(req, r, "packing_" + kind, reason=reason, revision=r.revision)
    follow(req, r)


def guard(job, target):
    if target in (Stage.LOADED, Stage.DEPARTED, Stage.CLOSED, Stage.CANCELLED):
        ensure(not job.client_loads.filter(state__in=OPEN).exists(), "请先核收或终止客户装载方案。")


def protect(job, attrs):
    if "customer" in attrs and job.customer_id != attrs["customer"].pk:
        ensure(not job.client_loads.exists(), "本票已有客户装载资料，请保留委托方。")
