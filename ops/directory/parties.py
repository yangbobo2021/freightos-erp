# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Count, Q
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import DESK, LEADS, Scoped, require
from ..boards.forms import pair
from ..models import Customer
from ..records import EditRecords, RecordSerializer
from ..report_read import consistent_read
from .catalogue import ProductSerializer, SiteSerializer
from .identity import card, decide, facts, matches, preview, stored, undo
from .validation import PARTIES, USES, compact, contact, hierarchy, names, normalized


class CustomerSerializer(RecordSerializer):
    shipment_count = serializers.IntegerField(read_only=True, default=0)
    aliases = serializers.ListField(
        child=serializers.CharField(max_length=160), required=False, max_length=20
    )
    segments = serializers.ListField(
        child=serializers.CharField(max_length=60), required=False, max_length=20
    )
    relations = serializers.MultipleChoiceField(choices=PARTIES, allow_empty=False, required=False)
    locale = serializers.RegexField(
        r"^[a-z]{2,3}(-[A-Z]{2})?$", required=False, allow_blank=True, max_length=12
    )

    class Meta(RecordSerializer.Meta):
        model = Customer
        exclude = (*RecordSerializer.Meta.exclude, "directory_terms")
        read_only_fields = (
            *RecordSerializer.Meta.read_only_fields,
            "duplicate_of",
            "international",
        )

    def validate(self, attrs):
        def read(key):
            return self.value(attrs, key)

        if self.instance and self.instance.duplicate_of_id:
            raise ValidationError("已确认为重复资料，需先由主管撤回结论。")
        if (
            self.instance
            and attrs.get("active") is False
            and (
                self.instance.duplicates.exists()
                or self.instance.subsidiaries.filter(active=True).exists()
            )
        ):
            raise ValidationError("尚有指向本单位的重复资料或启用的下级。")
        if "relations" in attrs:
            attrs["relations"] = sorted(attrs["relations"])
        hierarchy(self.instance, read("parent"))
        if read("registration") and (not read("country") or not compact(read("registration"))):
            raise ValidationError({"registration": "请指定登记地区并核对登记号。"})
        unchanged = self.instance and all(
            getattr(self.instance, k) == read(k) for k in ("phone", "phone_country", "country")
        )
        if not unchanged:
            contact(attrs, read, legacy=self.context.get("sheet", False))
        aliases = names(read("aliases"), "aliases")
        segments = names(read("segments"), "segments")
        if any(
            normalized(a) in (normalized(read("name")), normalized(read("local_name")))
            for a in aliases
        ):
            raise ValidationError({"aliases": "别名无需重复单位名称。"})
        attrs["directory_terms"] = "\n".join([*aliases, *segments, *read("relations")])
        return attrs


def review_data(req, org):
    related = Customer.objects.filter(workspace=req.workspace).order_by("name")
    members = []
    keys = set(normalized(s) for s in org.segments)
    if keys:
        predicate = Q()
        for entry in org.segments:
            predicate |= Q(directory_terms__icontains=entry)
        for p in related.filter(predicate, active=True).exclude(pk=org.pk).iterator(chunk_size=100):
            common = [s for s in p.segments if normalized(s) in keys]
            if common:
                members.append(dict(card(p), segments=common))
            if len(members) >= 50:
                break
    history = []
    for d in stored(req.workspace, org)[:40]:
        history.append(
            dict(
                id=d.pk,
                version=d.version,
                source=card(d.source),
                keeper=card(d.keeper),
                evidence=d.evidence,
                decision=d.decision,
                at=d.created_at,
                by=d.actor.user.get_username(),
                basis=d.basis,
                revoked=d.revoked_at,
                revoked_by=d.revoked_by.user.get_username() if d.revoked_by else "",
                reason=d.reason,
                current=d.revoked_at is None
                and (
                    d.decision == "duplicate"
                    or d.basis["left"] == facts(d.source)
                    and d.basis["right"] == facts(d.keeper)
                ),
            )
        )
    return dict(
        id=org.pk,
        version=org.version,
        parent=card(org.parent) if org.parent_id else None,
        keeper=card(org.duplicate_of) if org.duplicate_of_id else None,
        duplicates=[card(c) for c in related.filter(duplicate_of=org)[:50]],
        children=[card(c) for c in related.filter(parent=org)[:50]],
        peers=members,
        matches=matches(req.workspace, facts(org), org) if org.active else [],
        decisions=history,
        sites=SiteSerializer(
            org.sites.select_related("party").order_by("-active", "label")[:15], many=True
        ).data,
        products=ProductSerializer(
            org.cargo_profiles.select_related("customer").order_by("-active", "sku")[:15], many=True
        ).data,
    )


class Customers(EditRecords):
    write_roles = DESK
    action_roles = {"identify": LEADS, "revoke": LEADS}
    prefix = "C"
    queryset = Customer.objects.annotate(shipment_count=Count("shipments"))
    serializer_class = CustomerSerializer

    def perform_update(self, serializer):
        from ..dispatches.service import refresh

        super().perform_update(serializer)
        refresh(self.request, serializer.instance.dispatch_notices.all())
        from ..portal.grants import on_party

        on_party(self.request, serializer.instance)

    search_fields = (
        "number",
        "name",
        "local_name",
        "contact",
        "email",
        "phone",
        "international",
        "registration",
        "address",
        "directory_terms",
    )
    filters = {"active": "active", "parent": "parent_id", "country": "country"}

    @action(detail=True, methods=["get"])
    @consistent_read
    def directory(self, request, pk=None):
        return Response(review_data(request, self.get_object()))

    @action(detail=True, methods=["post"])
    def identify(self, request, pk=None):
        note = decide(request, self.get_object())
        return Response(dict(id=note.pk, version=note.version))

    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        note = undo(request, self.get_object())
        return Response(dict(id=note.pk, version=note.version))


class Compare(Scoped, APIView):
    readonly_post = True

    def get(self, request):
        return Response(
            dict(
                parties={k: pair(v) for k, v in PARTIES.items()},
                uses={k: pair(v) for k, v in USES.items()},
            )
        )

    @consistent_read
    def post(self, request):
        require(request, DESK)
        return Response(preview(request))
