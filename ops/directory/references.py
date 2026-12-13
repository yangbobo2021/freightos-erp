# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Resolve identified master data on write and keep a local copy on the business record."""

from decimal import Decimal

from django.db.models import Q
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import STAFF, Conflict, Scoped, positive_id, require, scoped
from ..models import CargoLine, Charge, Consol, Customer, Leg, Quote, Rate, Shipment
from ..records import RecordSerializer
from ..report_read import consistent_read
from .models import CargoProfile, DirectorySite

FIELDS = {
    Shipment: {"customer", "shipper", "consignee", "goods"},
    Rate: {"carrier"},
    Consol: {"carrier"},
    Quote: {"customer", "carrier", "goods"},
    Charge: {"party"},
    CargoLine: {"goods"},
    Leg: {"carrier"},
}
PROFILE = (
    "sku",
    "goods",
    "category",
    "country",
    "package_type",
    "hs_code",
    "temp_min",
    "temp_max",
    "length_cm",
    "width_cm",
    "height_cm",
)
IDENTITY = (
    "id",
    "number",
    "name",
    "local_name",
    "version",
    "country",
    "registration",
    "locale",
    "contact",
    "phone",
    "international",
    "email",
    "address",
    "terms_days",
)


def party(org, site=None):
    result = {k: getattr(org, k) for k in IDENTITY}
    if site:
        result["site"] = {
            k: getattr(site, k)
            for k in (
                "id",
                "number",
                "version",
                "label",
                "uses",
                "country",
                "place",
                "region",
                "city",
                "postal",
                "address",
                "time_zone",
                "contact",
                "email",
                "phone",
                "international",
            )
        }
    return result


def profile(product):
    def clean(v):
        return str(v) if isinstance(v, Decimal) else v

    return {
        k: clean(getattr(product, k))
        for k in ("id", "number", "version", "customer_id", "translation", *PROFILE)
    }


def ref(snap):
    item = {"id": snap["id"], "version": snap["version"]}
    if site := snap.get("site"):
        item.update(site=site["id"], site_version=site["version"])
    return item


def resolve(request, key, choice):
    if not isinstance(choice, dict):
        raise ValidationError("资料引用格式无效。")
    product = key == "goods"
    obj = scoped(request, CargoProfile if product else Customer, choice.get("id"))
    if str(obj.version) != str(choice.get("version")) or not obj.active:
        raise Conflict("单位或货品资料已变更，请重新选择。")
    if product:
        if choice.get("site"):
            raise ValidationError("货品资料不能指定单位网点。")
        return profile(obj)
    site = None
    if choice.get("site") is not None:
        site = scoped(request, DirectorySite, choice.get("site"))
        if (
            site.party_id != obj.pk
            or not site.active
            or str(site.version) != str(choice.get("site_version"))
        ):
            raise Conflict("网点与单位不符、停用或版本已变更。")
    return party(obj, site)


def values(key, snapshot, model):
    if key == "goods":
        keys = PROFILE if model == CargoLine else ("goods", "category")
        return {k: snapshot[k] for k in keys if snapshot[k] not in (None, "")}
    return {key: snapshot["id"] if key == "customer" else snapshot["name"]}


def equals(value, expected):
    if isinstance(value, Customer):
        return value.pk == expected
    if isinstance(value, Decimal):
        return value == Decimal(expected)
    return value == expected


def carrier_from_rate(attrs, source, previous, refs):
    if not source:
        return
    carrier = source.directory.get("carrier")
    if not carrier:
        return
    if "carrier" in refs and attrs["carrier"] != carrier:
        raise Conflict("本次选择与运价记载的承运商版本不一致。")
    if not previous or source.pk != previous.rate_id or "carrier" not in attrs:
        attrs["carrier"] = carrier


class DirectorySerializer(RecordSerializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict):
            return super().to_internal_value(data)
        model = self.Meta.model
        req = self.context["request"]
        previous = self.instance
        snapshots = dict(previous.directory) if previous else {}
        refs = data.get("references", {})
        if not isinstance(refs, dict) or set(refs) - FIELDS[model]:
            raise ValidationError({"references": "请选择当前单据支持的资料类型。"})
        data = data.copy()
        for key, choice in refs.items():
            snapshot = resolve(req, key, choice)
            snapshots[key] = snapshot
            for field, value in values(key, snapshot, model).items():
                if field not in data or data[field] in ("", None):
                    data[field] = value
        attrs = super().to_internal_value(data)
        for key, record in tuple(snapshots.items()):
            expected = values(key, record, model)
            if any(not equals(self.value(attrs, k), value) for k, value in expected.items()):
                if key in refs:
                    raise ValidationError({key: "选择的资料与填写内容有差异，请核实或解除引用。"})
                snapshots.pop(key)
        if model in (Shipment, Quote):
            client = self.value(attrs, "customer")
            if not previous or client.pk != previous.customer_id:
                if previous and model == Shipment:
                    cargo = previous.cargo_lines.filter(void_reason="").values_list(
                        "directory", flat=True
                    )
                    if any(row.get("goods", {}).get("customer_id") for row in cargo):
                        raise ValidationError(
                            {"customer": "已有货物明细选用原客户的专属货品，请先核对。"}
                        )
                snapshots.setdefault("customer", party(client))
            elif (
                model == Shipment
                and "customer" in refs
                and snapshots["customer"]["name"] != previous.customer_name
            ):
                raise Conflict("客户名称已变更，请保留原单票快照。")
        if model == Quote:
            carrier_from_rate(snapshots, self.value(attrs, "rate"), previous, refs)
        if model == Charge and "party" not in refs and attrs.get("direction") == "AR":
            job = attrs.get("shipment")
            source = job.directory.get("customer") if job else None
            if source and source["name"] == attrs.get("party"):
                snapshots["party"] = source
        if item := snapshots.get("goods"):
            client = (
                self.value(attrs, "shipment").customer
                if model == CargoLine
                else self.value(attrs, "customer")
            )
            if item["customer_id"] and (
                item["customer_id"] != client.pk or "goods" in refs and not client.active
            ):
                raise ValidationError({"goods": "该货品仅供指定的有效客户使用。"})
        if snapshots or previous and previous.directory:
            attrs["directory"] = snapshots
        return attrs


def on_conversion(quote, cargo):
    chosen = {key: value for key, value in quote.directory.items() if key in ("customer", "goods")}
    if client := chosen.get("customer"):
        side = "consignee" if quote.direction == "import" else "shipper"
        if client["name"] == cargo.get(side):
            chosen[side] = client
    return chosen


def price_party(quote, direction, name):
    chosen = quote.directory.get("customer" if direction == "AR" else "carrier")
    return dict(party=chosen) if chosen and chosen["name"] == name else {}


def address(snapshot):
    if site := snapshot.get("site"):
        return " ".join(
            dict.fromkeys(
                v
                for v in [
                    site["address"],
                    site["city"],
                    site["region"],
                    site["postal"],
                    site["country"],
                ]
                if v
            )
        )
    return snapshot.get("address", "")


def lookup(request, key, term):
    ws = request.workspace
    if key == "goods":
        q = CargoProfile.objects.filter(workspace=ws, active=True)
        shared = Q(customer=None)
        if cid := request.query_params.get("customer"):
            shared |= Q(customer_id=positive_id(cid), customer__active=True)
        q = q.filter(shared)
        if term:
            q = q.filter(
                Q(goods__icontains=term)
                | Q(sku__icontains=term)
                | Q(translation__icontains=term)
                | Q(hs_code__icontains=term)
                | Q(number__icontains=term)
            )
        yield from (profile(x) for x in q.order_by("sku", "id")[:30])
        return
    orgs = Customer.objects.filter(workspace=ws, active=True)
    sites = DirectorySite.objects.filter(workspace=ws, active=True, party__active=True)
    if source := request.query_params.get("customer"):
        if key == "customer":
            orgs = orgs.filter(pk=positive_id(source))
            sites = sites.filter(party_id=positive_id(source))
    if term:
        site_matches = sites.filter(
            Q(number__icontains=term)
            | Q(label__icontains=term)
            | Q(city__icontains=term)
            | Q(place__icontains=term)
            | Q(address__icontains=term)
        )
        orgs = orgs.filter(
            Q(number__icontains=term)
            | Q(name__icontains=term)
            | Q(local_name__icontains=term)
            | Q(directory_terms__icontains=term)
            | Q(address__icontains=term)
            | Q(email__icontains=term)
            | Q(registration__icontains=term)
            | Q(pk__in=site_matches.values("party_id"))
        )
    if key == "agent":
        for org in orgs.filter(relations__icontains='"agent"', duplicate_of=None).order_by(
            "name", "id"
        )[:30]:
            if "agent" in org.relations:
                yield party(org)
        return
    items = list(orgs.order_by("name", "id")[:25])
    choices = {}
    if term:
        for s in site_matches.filter(party_id__in=[o.pk for o in items]).order_by("label", "id")[
            :30
        ]:
            choices.setdefault(s.party_id, {})[s.pk] = s
    for s in sites.filter(party_id__in=[o.pk for o in items]).order_by("label", "id")[:60]:
        choices.setdefault(s.party_id, {})[s.pk] = s
    for org in sorted(items, key=lambda o: key not in o.relations):
        yield party(org)
        for location in choices.get(org.pk, {}).values():
            yield party(org, location)


class Lookup(Scoped, APIView):
    @consistent_read
    def get(self, request):
        require(request, STAFF)
        key = serializers.ChoiceField(
            choices=set.union(*FIELDS.values()) | {"agent"}
        ).run_validation(request.query_params.get("key"))
        term = serializers.CharField(max_length=160, allow_blank=True).run_validation(
            request.query_params.get("q", "")
        )
        return Response([dict(item, ref=ref(item)) for item in lookup(request, key, term)])
