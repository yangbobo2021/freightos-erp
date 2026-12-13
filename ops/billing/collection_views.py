# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Private follow-up queue. All changes are recorded after an explicit user action."""

from decimal import Decimal

from django.db.models import Max
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from ..access import FINANCE, Conflict, next_number, record_event, require, revise
from ..models import CURRENCIES, Membership, Payment, Role
from ..money import cash
from ..records import ReadRecords, ScopedKey
from ..report_read import consistent_read
from .collection import ACTIVE, Action, all_accounts, lookup, result


class Party(serializers.Serializer):
    party = serializers.CharField(max_length=160)
    currency = serializers.ChoiceField(choices=CURRENCIES)


class Follow(Party):
    digest = serializers.CharField(min_length=64, max_length=64)
    kind = serializers.ChoiceField(
        choices=(
            "contact",
            "promise",
            "reconcile",
            "assign",
            "escalate",
            "wait",
            "release",
            "close",
        )
    )
    channel = serializers.ChoiceField(
        choices=("email", "phone", "portal", "meeting", "other"), required=False
    )
    evidence = serializers.CharField(max_length=300)
    owner = ScopedKey(queryset=Membership.objects.filter(role__in=FINANCE))
    decision = serializers.CharField(max_length=300, required=False, allow_blank=True)
    next_on = serializers.DateField(required=False)
    pay_by = serializers.DateField(required=False)
    promised = serializers.DecimalField(19, 3, min_value=Decimal("0.001"), required=False)


def describe(a, items=None, bank=None):
    return dict(
        id=a.pk,
        number=a.number,
        kind=a.kind,
        party=a.party,
        currency=a.currency,
        occurred_on=a.occurred_on,
        actor=a.actor.user.username,
        owner=a.owner.user.username,
        next_on=a.next_on,
        channel=a.channel,
        evidence=a.evidence,
        decision=a.decision,
        snapshot=a.snapshot,
        advice=a.advice,
        created_at=a.created_at,
        released=a.released,
        promise=result(a, items, bank) if a.kind == "promise" and bank is not None else None,
    )


def record(req, *, payload=None):
    form = Follow(data=req.data if payload is None else payload, context={"request": req})
    form.is_valid(raise_exception=True)
    data = dict(form.validated_data)
    party = data["party"]
    code = data["currency"]
    card, previous, bank = lookup(req.workspace, party, code)
    if data.pop("digest") != card["digest"]:
        raise Conflict("账款、承诺或处理记录已更新，请重新核对。")
    kind = data["kind"]
    if not card["items"] and not previous:
        raise ValidationError("找不到该往来单位的应收明细。")
    if kind != card["advice"]["action"] and not data.get("decision"):
        raise ValidationError("请说明采用其他处理方式的原因。")
    day = timezone.localdate()
    if kind == "close":
        if Decimal(card["balance"]) or card["advice"]["action"] == "done":
            raise ValidationError("应收尚未结清或已归档。")
        data.pop("next_on", None)
    elif not data.get("next_on") or data["next_on"] < day:
        raise ValidationError("请指定今天或之后的跟进日期。")
    if kind in ("contact", "promise"):
        if not data.get("channel") or not Decimal(card["collectible"]):
            raise ValidationError("请核对已联系渠道及可催收金额。")
    else:
        data.pop("channel", None)
    commitment = next((a for a in previous if a.kind == "promise" and a.stop_at is None), None)
    active = bool(card["promise"] and card["promise"]["state"] in ACTIVE)
    if kind == "release" and not active:
        raise ValidationError("当前没有待处理承诺。")
    if kind == "close" and active:
        raise ValidationError("请先核实尚未兑现的承诺并登记结果。")
    if kind == "promise":
        if active:
            raise Conflict("请先核对并撤回未完成的承诺。")
        value = data.get("promised")
        if not value or value > Decimal(card["collectible"]) or value != cash(value, code):
            raise ValidationError("承诺金额超出可催收余额或原币精度。")
        if not data.get("pay_by") or data["pay_by"] < day:
            raise ValidationError("请提供今天或以后的承诺付款日。")
        if data["next_on"] > data["pay_by"]:
            raise ValidationError("跟进日不能晚于付款承诺日。")
    else:
        data.pop("pay_by", None)
        data.pop("promised", None)
    if kind in ("release", "promise"):
        latest = (
            Payment.objects.filter(workspace=req.workspace).aggregate(pk_max=Max("pk"))["pk_max"]
            or 0
        )
        if commitment:
            revise(
                commitment, stop_at=latest, released=data["evidence"] if kind == "release" else ""
            )
        data["start_after"] = latest
    ids = [c["id"] for c in card["items"] if c["collectible"]]
    snapshot = {k: card[k] for k in ("held", "overdue", "collectible", "balance", "days")}
    snapshot.update(ids=ids, items=[x for x in card["items"] if x["collectible"]])
    row = Action.objects.create(
        **data,
        actor=req.member,
        occurred_on=day,
        workspace=req.workspace,
        number=next_number(req.workspace, "RC"),
        advice=card["advice"],
        snapshot=snapshot,
        digest=card["digest"],
    )
    record_event(
        req,
        row,
        kind,
        party=party,
        currency=code,
        amount=row.promised,
        owner=row.owner_id,
        next_on=row.next_on,
        suggestion=row.advice["action"],
        previous=commitment.pk if commitment else None,
    )
    return row


class Output(serializers.BaseSerializer):
    def to_representation(self, o):
        return describe(o)


class Collections(ReadRecords):
    commercial_only = True
    queryset = Action.objects.select_related("owner__user", "actor__user")
    serializer_class = Output
    write_roles = FINANCE
    search_fields = ("number", "party", "evidence")
    filters = {"party": "party", "currency": "currency", "kind": "kind"}

    def get_queryset(self):
        require(self.request, (*FINANCE, Role.AUDITOR))
        return super().get_queryset()

    def create(self, request):
        return Response(describe(record(request)), status=201)

    @action(detail=False, methods=["get"])
    @consistent_read
    def account(self, request):
        self.get_queryset()
        form = Party(data=request.query_params)
        form.is_valid(raise_exception=True)
        card, actions, bank = lookup(request.workspace, **form.validated_data)
        page = self.paginate_queryset(actions)
        return Response(
            {
                **card,
                "history": [describe(a, card["items"], bank) for a in page],
                "history_count": len(actions),
            }
        )

    @action(detail=False, methods=["get"])
    @consistent_read
    def queue(self, request):
        self.get_queryset()
        params = request.query_params
        selected = {}
        if term := params.get("q", "").strip():
            selected["party__icontains"] = term[:160]
        if code := params.get("currency"):
            selected["currency"] = serializers.ChoiceField(choices=CURRENCIES).run_validation(code)
        rules = {
            "all": lambda a: True,
            "todo": lambda a: a["rank"] < 3,
            "mine": lambda a: a["owner"] == request.member.pk,
            "due": lambda a: a["due"],
            "held": lambda a: Decimal(a["held"]) > 0,
            "overdue": lambda a: Decimal(a["collectible"]) > 0,
            "promise": lambda a: a["promise"] and a["promise"]["state"] in ACTIVE,
            "broken": lambda a: a["promise"] and a["promise"]["state"] == "missed",
        }
        key = serializers.ChoiceField(choices=list(rules)).run_validation(
            params.get("view", "todo")
        )
        cases = all_accounts(request.workspace, **selected)
        counts = {k: sum(bool(rule(a)) for a in cases) for k, rule in rules.items()}
        rows = [a for a in cases if rules[key](a)]
        return Response(dict(results=self.paginate_queryset(rows), count=len(rows), views=counts))
