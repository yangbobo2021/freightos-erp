# SPDX-FileCopyrightText: 2026 yangbobo2021
"""On-demand statements plus immutable editions for sent or reconciled periods."""

from decimal import Decimal

from django.db.models import F
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from ..access import FINANCE, Conflict, next_number, record_event
from ..records import ReadRecords, text_input
from ..report_read import consistent_read
from ..reportbook import export
from .models import StatementEdition
from .period import FIELDS, period_report, scope

MONEY_LABELS = {
    "opening": ("期初未结", "Opening"),
    "transfer": ("期初迁入净额", "Net carried in"),
    "booked": ("开立", "Billed"),
    "credits": ("冲减", "Credits"),
    "bank": ("同币核销", "Same-currency settlement"),
    "fx_applied": ("异币抵账净额", "Net cross-currency settlement"),
    "fx_cash": ("异币收付净额", "Net cross-currency cash"),
    "reversed": ("收付冲回", "Reversals"),
    "offset": ("预款抵扣", "Deposit applied"),
    "restored": ("抵扣冲回", "Reinstated"),
    "closing": ("期末未结", "Closing"),
    "tax": ("其中净税额", "Net tax"),
    "advance_opening": ("期初预款", "Opening advances"),
    "advances": ("新增预款", "New advances"),
    "refunds": ("余款退回", "Refunds"),
    "available": ("期末预款", "Unused advances"),
    "cash": ("现金净额", "Net cash"),
    "overdue": ("逾期金额", "Overdue"),
    "current": ("未逾期", "Current"),
    "late30": ("逾期 1–30 天", "1–30 days"),
    "late60": ("逾期 31–60 天", "31–60 days"),
    "late90": ("逾期 61–90 天", "61–90 days"),
    "older": ("逾期超过 90 天", "Over 90 days"),
}
COMMON = {
    "party": ("往来单位", "Party"),
    "currency": ("币种", "Currency"),
    "inferred": ("有推定日", "Inferred date"),
    "items": ("本期变动数", "Entries"),
    "count": ("未结项", "Open items"),
    "day": ("发生日", "Effective"),
    "event": ("事项", "Event"),
    "reference": ("凭据", "Reference"),
    "invoice": ("原账单", "Bill"),
    "job": ("单票号", "Shipment"),
    "number": ("费用或申请号", "Charge or request"),
    "item": ("项目", "Service"),
    "transaction": ("流水号", "Transfer ID"),
    "delta": ("未结变动", "Account change"),
    "cash_delta": ("异币银行变动", "Cross-currency bank change"),
    "funds": ("预款变动", "Advance change"),
    "balance": ("未结余额", "Amount due"),
    "issued": ("开立日", "Issued"),
    "due": ("到期日", "Due"),
    "days": ("逾期天数", "Days overdue"),
    "amount": ("有效金额", "Amount after credits"),
    "paid": ("已核销", "Settled"),
    **MONEY_LABELS,
}
EVENTS = {
    "opening": ("期初转入", "Balance brought forward"),
    "opening_return": ("期初转回", "Balance returned"),
    "invoice": ("开立", "Invoice"),
    "payment": ("收付", "Bank settlement"),
    "fx_payment": ("异币抵账", "Cross-currency settlement"),
    "fx_reversal": ("异币抵账冲回", "Settlement reversed"),
    "fx_cash": ("异币银行收付", "Cross-currency bank transfer"),
    "fx_return": ("异币银行冲回", "Bank transfer reversed"),
    "reversal": ("收付冲回", "Reversal"),
    "credit": ("冲减", "Credit"),
    "void": ("作废", "Void"),
    "advance": ("预收预付", "Advance"),
    "refund": ("退回", "Refund"),
    "offset": ("抵扣", "Applied advance"),
    "restore": ("抵扣冲回", "Reinstatement"),
}
MONETARY = set(FIELDS) | {"cash_delta", "delta", "funds", "balance", "amount", "paid"}


def workbook(request, report, number="", *, public=False):
    en = int(request.query_params.get("lang") == "en")
    d = report["period"]
    code = d.get("currency", "")
    caption = " · ".join(
        filter(
            None,
            [
                report["office"],
                d["direction"],
                d.get("party"),
                code,
                d["from_on"] + " – " + d["as_of"],
                number,
            ],
        )
    )

    def value(r, k):
        v = r.get(k, "0") if k in ("transfer", "fx_applied", "fx_cash", "cash_delta") else r[k]
        if k in MONETARY:
            return Decimal(v)
        if k == "event":
            return EVENTS[v][en]
        if k == "inferred":
            return ("是", "Yes")[en] if v else ""
        if k == "days":
            return max(v, 0)
        return v

    def table(zh, name, keys, rows):
        if public:
            keys = [k for k in keys if k not in ("reference", "number", "transaction")]
        return (
            name if en else zh,
            caption,
            [
                (COMMON[k][en], 34 if k in ("party", "item", "reference", "invoice") else 21)
                for k in keys
            ],
            ([value(r, k) for k in keys] for r in rows),
        )

    keys = ["party", "currency", "count", "items", *MONEY_LABELS, "inferred"]
    if "summary" in report:
        for key in ("transfer", "fx_applied", "fx_cash"):
            if key not in report["summary"]:
                keys.remove(key)
        tables = [
            table("对账单", "Summary", keys, [report["summary"]]),
            table(
                "期间明细",
                "Transactions",
                [
                    "day",
                    "event",
                    "reference",
                    "invoice",
                    "job",
                    "item",
                    "number",
                    "transaction",
                    "delta",
                    *(["cash_delta"] if "fx_cash" in report["summary"] else []),
                    "balance",
                    "funds",
                    "available",
                    "inferred",
                ],
                report["history"],
            ),
            table(
                "未结明细",
                "Open items",
                [
                    "invoice",
                    "job",
                    "item",
                    "number",
                    "issued",
                    "due",
                    "days",
                    "amount",
                    "paid",
                    "balance",
                    "inferred",
                ],
                report["open"],
            ),
        ]
    else:
        tables = [
            table("原币合计", "Currency totals", keys[1:], report["totals"].values()),
            table("往来明细", "Accounts", keys, report["results"]),
        ]
    return export(number or "Portfold-" + d["direction"] + "-" + d["as_of"], tables)


class Edition(serializers.BaseSerializer):
    def to_representation(self, obj):
        result = dict(
            id=obj.pk,
            number=obj.number,
            from_on=obj.from_on,
            as_of=obj.as_of,
            party=obj.party,
            direction=obj.direction,
            currency=obj.currency,
            actor=obj.actor.user.username,
            created_at=obj.created_at,
            digest=obj.digest,
            summary=obj.overview if hasattr(obj, "overview") else obj.payload["summary"],
        )
        if self.context["view"].action != "list":
            result["report"] = obj.payload
            if self.context["request"].member.role in FINANCE and obj.direction == "AR":
                from ..portal.reconciliation import threads

                result.update(threads=threads(obj), version=obj.version)
        return result


class Statements(ReadRecords):
    queryset = StatementEdition.objects.select_related("actor__user")
    serializer_class = Edition
    commercial_only = True
    write_roles = FINANCE
    filters = {"party": "party", "direction": "direction", "currency": "currency"}
    search_fields = ("number", "party")

    def get_queryset(self):
        q = super().get_queryset()
        if self.action == "list":
            q = q.defer("payload").annotate(overview=F("payload__summary"))
        return q

    @action(detail=False, methods=["get"])
    @consistent_read
    def period(self, request):
        d = scope(request.query_params)
        data = period_report(request.workspace, d)
        if request.query_params.get("export") == "1":
            return workbook(request, data)
        if "results" in data:
            rows = data["results"]
            data["count"] = len(rows)
            data["results"] = self.paginate_queryset(rows)
        return Response(data)

    @action(detail=True, methods=["get", "post"])
    @consistent_read
    def portal(self, request, pk=None):
        from ..portal.reconciliation import manage

        return manage(request, self.get_object())

    @action(detail=True, methods=["get"])
    def sheet(self, request, pk=None):
        obj = self.get_object()
        return workbook(request, obj.payload, obj.number)

    def create(self, request):
        d = scope(request.data, detail=True)
        digest = text_input(request, "digest", 64)
        data = period_report(request.workspace, d)
        if digest != data["digest"]:
            raise Conflict("期间数据已更新，请重新核对。")
        existing = self.get_queryset().filter(digest=digest).first()
        if existing:
            return self.saved(existing)
        edition = StatementEdition.objects.create(
            workspace=request.workspace,
            number=next_number(request.workspace, "ST"),
            actor=request.member,
            payload=data,
            digest=digest,
            **d,
        )
        record_event(
            request, edition, "freeze", digest=digest, amount=data["summary"]["closing"], **d
        )
        return Response(self.get_serializer(edition).data, status=201)
