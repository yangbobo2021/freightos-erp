# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import STAFF, check_version, next_number, record_event, revise, scoped
from ..boards.forms import pair
from ..models import Membership
from ..movement import Category, Direction, Mode
from .access import TYPES
from .models import DeskSeat, DeskTeam


class Place(serializers.Serializer):
    member = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    active = serializers.BooleanField(default=True)
    capacity = serializers.IntegerField(min_value=1, max_value=1000)
    away_until = serializers.DateField(allow_null=True, default=None)


class Settings(serializers.Serializer):
    id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    name = serializers.CharField(max_length=100)
    active = serializers.BooleanField(default=True)
    minutes = serializers.IntegerField(min_value=1, max_value=525600)
    urgent = serializers.IntegerField(min_value=1, max_value=525600)
    modes = serializers.MultipleChoiceField(choices=Mode.choices, default=list)
    directions = serializers.MultipleChoiceField(choices=Direction.choices, default=list)
    categories = serializers.MultipleChoiceField(choices=Category.choices, default=list)
    types = serializers.MultipleChoiceField(choices=TYPES, default=list)
    seats = Place(many=True, max_length=250)


def teams(ws):
    return (
        DeskTeam.objects.filter(workspace=ws)
        .prefetch_related(
            Prefetch(
                "seats",
                DeskSeat.objects.filter(workspace=ws).select_related("member__user").order_by("pk"),
            )
        )
        .order_by("name", "id")
    )


def person(m):
    return dict(
        id=m.pk,
        name=m.user.first_name or m.user.username,
        username=m.user.username,
        role=m.role,
        active=m.active and m.user.is_active and m.role in STAFF,
    )


def profile(team):
    return dict(
        id=team.pk,
        version=team.version,
        number=team.number,
        name=team.name,
        active=team.active,
        modes=team.modes,
        directions=team.directions,
        categories=team.categories,
        types=team.types,
        minutes=team.minutes,
        urgent=team.urgent,
    )


def status(seat):
    if not seat.active:
        return "paused"
    if not (seat.member.active and seat.member.user.is_active and seat.member.role in STAFF):
        return "inactive"
    if seat.away_until and seat.away_until >= timezone.localdate():
        return "away"
    return ""


def describe(team):
    return dict(
        profile(team),
        seats=[
            dict(
                member=s.member_id,
                person=person(s.member),
                active=s.active,
                capacity=s.capacity,
                away_until=s.away_until,
                reason=status(s),
            )
            for s in team.seats.all()
        ],
    )


def metadata(req, extended):
    items = teams(req.workspace)
    if not extended:
        return dict(
            teams=[profile(t) for t in items.prefetch_related(None)],
            types={k: pair(name) for k, name in TYPES.items()},
        )
    return dict(
        teams=[describe(t) for t in items],
        types={k: pair(name) for k, name in TYPES.items()},
        people=[
            person(p)
            for p in Membership.objects.filter(
                workspace=req.workspace, active=True, user__is_active=True, role__in=STAFF
            )
            .select_related("user")
            .order_by("user__username")
        ],
    )


def save(req):
    form = Settings(data=req.data)
    form.is_valid(raise_exception=True)
    data = dict(form.validated_data)
    ws = req.workspace
    editing = data.pop("id", None)
    team = None
    if editing:
        team = scoped(req, DeskTeam, editing)
        check_version(req, team)
    if data["urgent"] > data["minutes"]:
        raise ValidationError("紧急任务的目标用时应不超过普通任务。")
    seats = data.pop("seats")
    if len({s["member"] for s in seats}) != len(seats):
        raise ValidationError("同一成员不能加入两次。")
    if data["active"] and not any(s["active"] for s in seats):
        raise ValidationError("启用团队至少需要一名可用成员。")
    ids = [s["member"] for s in seats]
    members = Membership.objects.filter(workspace=ws).select_related("user").in_bulk(ids)
    existing = {} if not team else {s.member_id: s for s in team.seats.all()}
    if set(members) != set(ids) or any(
        not person(members[s["member"]])["active"] and (s["active"] or s["member"] not in existing)
        for s in seats
    ):
        raise ValidationError("请核实成员所属公司、启用状态和业务岗位。停用成员需移除或暂停。")
    for key in ["modes", "directions", "categories", "types"]:
        data[key] = sorted(data[key])
    if team:
        before = describe(team)
        revise(team, **data)
        team.seats.exclude(member_id__in=ids).delete()
    else:
        before = None
        team = DeskTeam.objects.create(workspace=ws, number=next_number(ws, "DT"), **data)
    for seat in seats:
        mid = seat.pop("member")
        if mid in existing:
            revise(existing[mid], **seat)
        else:
            DeskSeat.objects.create(workspace=ws, team=team, member=members[mid], **seat)
    after = describe(teams(ws).get(pk=team.pk))
    record_event(req, team, "change_team" if editing else "create_team", before=before, after=after)
    return after
