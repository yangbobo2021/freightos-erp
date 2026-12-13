# SPDX-FileCopyrightText: 2026 yangbobo2021
from zoneinfo import ZoneInfo

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import Scoped, check_version, record_event, revise
from .models import Audit, Charge, Location, Membership, Role, Workspace
from .ports import PORTS
from .records import EditRecords, RecordSerializer
from .regions import COUNTRY_CODES, TIME_ZONES, currencies, master_data


class Geography(Scoped, APIView):
    def get(self, request):
        return Response(master_data())


class CompanyForm(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    code = serializers.RegexField(r"^[A-Z0-9][A-Z0-9_-]{1,23}$")
    country = serializers.ChoiceField(choices=COUNTRY_CODES)
    time_zone = serializers.ChoiceField(choices=TIME_ZONES)
    base_currency = serializers.ChoiceField(choices=currencies())
    language = serializers.ChoiceField(choices=("zh", "en"), allow_blank=True, required=False)
    tax_number = serializers.CharField(max_length=90, allow_blank=True, required=False)
    address = serializers.CharField(max_length=400, allow_blank=True, required=False)


def profile(org):
    return {
        "id": org.id,
        "version": org.version,
        "entity_type": org.entity_type,
        "today": timezone.localdate(timezone=ZoneInfo(org.time_zone)),
        **CompanyForm(org).data,
    }


class Offices(Scoped, APIView):
    def get(self, request):
        own = request.workspace
        return Response(
            {
                "current": profile(own),
                "currency_locked": Charge.objects.filter(workspace=own).exists(),
                "offices": [
                    profile(w)
                    for w in own.units.filter(
                        membership__user=request.user, membership__active=True
                    ).order_by("code")
                ],
            }
        )

    def post(self, request):
        here = request.workspace
        check_version(request, here)
        form = CompanyForm(data=request.data)
        form.is_valid(raise_exception=True)
        fields = form.validated_data
        action = serializers.ChoiceField(choices=["update", "branch", "company"]).run_validation(
            request.data.get("action")
        )
        if action == "update":
            if fields["base_currency"] != here.base_currency and (
                here.entity_type == "branch" or here.units.filter(entity_type="branch").exists()
            ):
                raise ValidationError("请保留公司和所属分支的统一本位币。")
            if (here.parent_id and here.parent.code == fields["code"]) or here.units.filter(
                code=fields["code"]
            ).exists():
                raise ValidationError({"code": "机构代码与关联机构重复。"})
            if (
                fields["base_currency"] != here.base_currency
                and Charge.objects.filter(workspace=here).exists()
            ):
                raise ValidationError("已有费用记录，不能直接更改本位币。")
            before = CompanyForm(here).data
            revise(here, **fields)
            record_event(request, here, "office_profile", here.name, before=before, after=fields)
            return Response(profile(here))
        if here.training:
            raise ValidationError("请从正式机构建立公司或分支。")
        if here.entity_type == "branch":
            raise ValidationError("请在所属公司下建立其他公司或分支。")
        if fields["code"] == here.code:
            raise ValidationError({"code": "请使用不同的机构代码。"})
        if action == "branch" and fields["base_currency"] != here.base_currency:
            raise ValidationError("分支须使用所属公司的本位币。独立核算请选择公司。")
        office = Workspace.objects.create(parent=here, entity_type=action, **fields)
        Membership.objects.create(workspace=office, user=request.user, role=Role.ADMIN)
        record_event(
            request,
            here,
            "open_office",
            office.name,
            office=office.pk,
            kind=action,
            code=office.code,
        )
        Audit.objects.create(
            workspace=office,
            user=request.user,
            resource="workspace",
            target=office.pk,
            label=office.name,
            action="setup",
            changes={"kind": action, "code": office.code},
        )
        return Response(profile(office), status=201)


class LocationSerializer(RecordSerializer):
    class Meta(RecordSerializer.Meta):
        model = Location

    def validate(self, attrs):
        code = self.value(attrs, "code")
        country = self.value(attrs, "country")
        if country not in COUNTRY_CODES or not code.startswith(country):
            raise ValidationError({"code": "地点代码必须以所选国家或地区代码开头。"})
        if self.value(attrs, "time_zone") not in TIME_ZONES:
            raise ValidationError({"time_zone": "请选择有效的 IANA 时区。"})
        if code in PORTS or (self.instance and self.instance.code != code):
            raise ValidationError({"code": "请保留内置地点和已登记地点代码。"})
        return attrs


class Locations(EditRecords):
    queryset = Location.objects.all()
    serializer_class = LocationSerializer
    search_fields = ("zh", "en", "country", "code")
    filters = {"country": "country", "kind": "kind"}
    order = ("code",)


def location_map(workspace, commercial=False):
    from .airports import airports
    from .models import Consol, Quote, Rate, Shipment

    result = PORTS.copy()
    # Only add airports in actual use, keeping the initial desktop payload small.
    for model in (Shipment, Consol, Rate, Quote) if commercial else (Shipment, Consol):
        for origin, destination in (
            model.objects.filter(workspace=workspace, mode="air")
            .values_list("origin", "destination")
            .distinct()
        ):
            for code in (origin, destination):
                candidate = airports().get(code[-3:])
                if candidate and candidate["code"] == code:
                    result.setdefault(code, candidate)
    for loc in Location.objects.filter(workspace=workspace).iterator():
        result[loc.code] = {
            "zh": loc.zh,
            "en": loc.en,
            "lat": float(loc.lat),
            "lon": float(loc.lon),
            "country": loc.country,
            "kind": loc.kind,
            "time_zone": loc.time_zone,
        }
    return result
