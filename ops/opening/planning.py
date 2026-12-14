# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve legacy keys and authorizations before the first business write."""

from collections import defaultdict
from contextlib import contextmanager
from itertools import batched

from rest_framework.exceptions import ValidationError

from ..access import DESK, Conflict
from ..billing.identity import identity, key
from ..localization import english, error_fields
from ..localization import message as localized
from ..models import Consol, Container, Customer, Membership, Shipment
from ..movement import LANE_FIELDS, Mode, itinerary
from ..sea.loads import box_code
from ..transport import ConsolSerializer, ShipmentSerializer
from . import reservations as refs
from .sheets import FIELDS, REQUIRED, normalize
from .validation import (
    Box,
    Cargo,
    Handoffs,
    JobInfo,
    MasterKey,
    Milestone,
    Segment,
    aligned,
    as_line,
    flat,
    read,
    times,
)

INFO = {
    "external",
    "opened_on",
    "party_number",
    "party",
    "stage",
    "master",
    "consol",
    "owner",
    "followup",
    "due_on",
}
SHIPMENT_FIELDS = set(FIELDS["jobs"]) - INFO
CHILDREN = ("events", "boxes", "cargo", "legs")


def reason(error, tab):
    fields = error_fields(error.detail)
    titles = {} if english() else FIELDS[tab]

    def first(v):
        if isinstance(v, dict):
            return " · ".join(
                (titles.get(k, k) + " " if k != "non_field_errors" else "") + first(m)
                for k, m in v.items()
            )
        if isinstance(v, (tuple, list)):
            return first(v[0]) if v else ""
        return str(v)

    return first(fields)


def validate_required(sheet, data):
    if missing := REQUIRED[sheet] - data.keys():
        labels = FIELDS[sheet]
        raise ValidationError(
            localized(
                "请补齐必填内容 {0}",
                ", ".join(k if english() else labels[k] for k in labels if k in missing),
            )
        )


def unique(keys, code):
    k = key(code)
    if k in keys:
        raise ValidationError("原主单、单票、分单号或柜号重复，请核对已存在和待审的记录。")
    keys.add(k)


def lane(record):
    return tuple(getattr(record, k) for k in LANE_FIELDS)


def master_snapshot(row, attrs):
    return dict(row=row, **flat(attrs))


class Plan:
    def __init__(self, request, details, raw, own):
        self.ws = request.workspace
        self.system = details["system"]
        self.ctx = dict(request=request, cutoff=details["cutoff"], opening=own)
        self.issues = []
        self.masters = {}
        self.data = raw
        self.children = defaultdict(lambda: defaultdict(list))
        self.used = set()
        self.direct = set()
        self.unique_master = set()
        self.unique_job = set()
        self.existing = {
            k: refs.existing(
                self.ws, k, self.system, [d.get(field, "") for _, d in raw[sheet]], own
            )
            for k, sheet, field in (("job", "jobs", "external"), ("master", "masters", "master"))
        }
        self.clients = {
            o.number: o
            for o in Customer.objects.filter(
                workspace=self.ws,
                active=True,
                duplicate_of=None,
                number__in={d.get("party_number", "").upper() for _, d in raw["jobs"]},
            )
        }
        self.owners = {
            m.user.username: m
            for m in Membership.objects.filter(
                workspace=self.ws,
                active=True,
                role__in=DESK,
                user__is_active=True,
                user__username__in={d.get("owner", "") for _, d in raw["jobs"]},
            ).select_related("user")
        }
        self.consols = {
            s.number: s
            for s in Consol.objects.filter(
                workspace=self.ws, number__in={d.get("consol", "").upper() for _, d in raw["jobs"]}
            )
        }
        self.numbers = defaultdict(set)
        for sheet, field, query in [
            ("masters", "mbl", Consol.objects.filter(workspace=self.ws)),
            ("jobs", "hbl", Shipment.objects.filter(workspace=self.ws)),
            ("boxes", "code", Container.objects.filter(workspace=self.ws, returned=False)),
        ]:
            values = {d[field].upper() for _, d in raw[sheet] if field in d}
            if field == "mbl":
                values |= {
                    v[:3] + "-" + v[3:]
                    for v in {v.replace(" ", "").replace("-", "") for v in values}
                    if len(v) == 11 and v.isdigit()
                }
            if field == "code":
                values = {v.replace(" ", "").replace("-", "") for v in values}
            for block in batched(values, 400):
                matched = query.filter(**{field + "__in": block}).values_list(field, flat=True)
                self.numbers[field].update(map(key, matched))

    def check_source(self, kind, value):
        unique(self.unique_master if kind == "master" else self.unique_job, value)
        if identity(kind, self.system, value) in self.existing[kind]:
            raise ValidationError("原记录已交接或正在复核，请核对原系统记录号。")

    @contextmanager
    def attempt(self, tab, n):
        try:
            yield
        except (ValidationError, Conflict) as error:
            self.issues.append(dict(sheet=tab, row=n, message=reason(error, tab)))

    def parents(self):
        for n, source in self.data["masters"]:
            with self.attempt("masters", n):
                raw = normalize(source)
                validate_required("masters", raw)
                name = read(MasterKey(data=raw))["master"]
                self.check_source("master", name)
                attrs = read(ConsolSerializer(data=raw, context=self.ctx))
                if attrs.get("mbl"):
                    unique(self.numbers["mbl"], attrs["mbl"])
                if attrs["etd"].year < 1900:
                    raise ValidationError("请核实预计启运日期。")
                master = Consol(workspace=self.ws, **attrs)
                self.masters[key(name)] = (master, master_snapshot(n, dict(master=name, **attrs)))
        codes = {key(r["external"]) for _, r in self.data["jobs"] if "external" in r}
        for tab in CHILDREN:
            for n, source in self.data[tab]:
                with self.attempt(tab, n):
                    raw = normalize(source)
                    validate_required(tab, raw)
                    if key(raw["external"]) not in codes:
                        raise ValidationError("请填写单票表中对应的原单票号。")
                    self.children[key(raw["external"])][tab].append((n, raw))

    def components(self, code, job):
        ctx = dict(self.ctx, planned=job)
        rows = self.children[key(code)]
        data = {k: [] for k in CHILDREN}
        lines = []
        legs = []
        previous = None
        for n, raw in rows["events"]:
            with self.attempt("events", n):
                attrs = read(Milestone(data=raw, context=ctx))
                if previous and attrs["occurred_on"] < previous:
                    raise ValidationError("节点日期应不早于上一节点且不晚于今天。")
                steps = itinerary(job.direction)
                index = len(data["events"]) + 1
                if index >= len(steps) or steps[index] != attrs["stage"]:
                    raise ValidationError("请按下一运输节点推进。")
                previous = attrs["occurred_on"]
                data["events"].append(dict(row=n, **flat(attrs)))
        for n, raw in rows["boxes"]:
            with self.attempt("boxes", n):
                code = box_code(raw["code"])
                unique(self.numbers["code"], code)
                attrs = read(Box(data=dict(raw, code=code), context=ctx))
                as_line(data["boxes"], Box, n, attrs)
        for n, raw in rows["cargo"]:
            with self.attempt("cargo", n):
                attrs = read(Cargo(data=raw, context=ctx))
                lines.append(as_line(data["cargo"], Cargo, n, attrs))
        for n, raw in rows["legs"]:
            with self.attempt("legs", n):
                times(raw)
                attrs = read(Segment(data=raw, context=ctx))
                actual = read(Handoffs(data=raw, context=ctx))
                legs.append(as_line(data["legs"], Segment, n, attrs, actual))
        return data, lines, legs

    def job(self, n, source):
        raw = normalize(source)
        validate_required("jobs", raw)
        info = read(JobInfo(data=raw, context=self.ctx))
        self.check_source("job", info["external"])
        customer = self.clients.get(info["party_number"].upper())
        if not customer or key(customer.name) != key(info["party"]):
            raise ValidationError("请核对本机构启用中的单位编号与往来方名称。")
        owner = self.owners.get(info.get("owner"))
        if "owner" in info and not owner:
            raise ValidationError("接手人应为本机构在岗且可办理单票的团队成员。")
        data = {k: v for k, v in raw.items() if k in SHIPMENT_FIELDS}
        data["customer"] = customer.pk
        if owner:
            data["owner"] = owner.pk
        master = created = existing = identity_key = None
        if "master" in info:
            identifier = key(info["master"])
            if identifier not in self.masters:
                raise ValidationError("请填写主单表中对应的原主单记录号。")
            master, created = self.masters[identifier]
            identity_key = ("new", identifier)
        elif "consol" in info:
            master = self.consols.get(info["consol"].upper())
            if not master:
                raise ValidationError("请核对本机构已有的集运编号。")
            data["consol"] = master.pk
            existing = dict(
                id=master.pk,
                number=master.number,
                version=master.version,
                carrier=master.carrier,
                vessel=master.vessel,
                voyage=master.voyage,
                mbl=master.mbl,
                etd=master.etd.isoformat(),
                eta=master.eta.isoformat(),
            )
            identity_key = ("existing", master.pk)
        fields = read(ShipmentSerializer(data=data, context=self.ctx))
        job = Shipment(workspace=self.ws, **fields)
        if job.hbl:
            unique(self.numbers["hbl"], job.hbl)
        if master:
            if lane(master) != lane(job):
                raise ValidationError("集运与单票的地点、方式或方向不符。")
            if identity_key in self.direct or (job.direct and identity_key in self.used):
                raise ValidationError("直单必须独占主运单。")
            self.used.add(identity_key)
            if job.direct:
                self.direct.add(identity_key)
            if master.mode == Mode.AIR and master.mbl:
                from ..air.guards import canonical

                canonical(master.mbl)
        pieces, lines, legs = self.components(info["external"], job)
        aligned(job, info["stage"], pieces["events"], master, pieces["boxes"], lines, legs)
        supplied = flat(info, ("master", "consol", "owner", "direct", "party", "party_number"))
        return dict(
            row=n,
            **supplied,
            **flat(fields, ("consol", "customer_name")),
            party=customer.name,
            party_number=customer.number,
            customer_version=customer.version,
            assignee=owner.user.username if owner else "",
            owner_role=owner.role if owner else "",
            master=created,
            existing=existing,
            **pieces,
        )

    def run(self):
        self.parents()
        output = []
        for n, row in self.data["jobs"]:
            with self.attempt("jobs", n):
                count = len(self.issues)
                proposed = self.job(n, row)
                if len(self.issues) == count:
                    output.append(proposed)
        for k, (_, row) in self.masters.items():
            if ("new", k) not in self.used:
                self.issues.append(
                    dict(
                        sheet="masters",
                        row=row["row"],
                        message=localized("此主单没有对应的有效单票。"),
                    )
                )
        return output, sorted(
            self.issues, key=lambda i: (tuple(FIELDS).index(i["sheet"]), i["row"])
        )
