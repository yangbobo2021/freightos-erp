# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Internal settlement register. Customer statements remain a separate surface."""

from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from ..access import FINANCE, LEADS, Conflict, require
from ..models import CURRENCIES, Role
from ..records import ReadRecords
from ..report_read import consistent_read
from ..reportbook import export
from . import journal, lock
from . import period_close as closing
from .models import PeriodReview
from .statements import EVENTS

EVENTS = {
    **EVENTS,
    "accrued": ("成本预提", "Accrual"),
    "cleared": ("收单解除", "Accrual cleared"),
    "released": ("撤回预提", "Accrual released"),
}


def brief(r):
    if not r:
        return None
    return dict(
        id=r.pk,
        number=r.number,
        operation=r.operation,
        state=r.state,
        through=r.through,
        count=r.summary["count"],
        inferred=r.summary["inferred"],
        after=r.summary["after"],
        digest=r.digest,
    )


class Review(serializers.BaseSerializer):
    def to_representation(self, r):
        person = self.context["request"].member
        mine = r.applicant_id == person.pk
        return dict(
            **brief(r),
            version=r.version,
            applicant=r.applicant.user.username,
            reason=r.reason,
            reviewer=r.reviewer.user.username if r.reviewer_id else "",
            comment=r.decision,
            created_at=r.created_at,
            reviewed_at=r.reviewed_at,
            acknowledged=r.acknowledged,
            previous=r.previous_id,
            target=r.target_id,
            can_withdraw=r.state == "pending" and mine and person.role in FINANCE,
            can_decide=r.state == "pending" and not mine and person.role in LEADS,
        )


class Selection(serializers.Serializer):
    through = serializers.DateField(default=timezone.localdate)
    page = serializers.IntegerField(min_value=1, default=1)
    limit = serializers.IntegerField(min_value=1, max_value=100, default=25)
    currency = serializers.ChoiceField(choices=CURRENCIES, required=False)
    account = serializers.ChoiceField(choices=tuple(journal.ACCOUNTS), required=False)
    event = serializers.ChoiceField(choices=tuple(EVENTS), required=False)
    q = serializers.CharField(max_length=160, default="", allow_blank=True)
    inferred = serializers.BooleanField(default=False)


class Results:
    """Keep only the requested page. Never restrict the period-wide totals to a search."""

    def __init__(self, d):
        self.d = d
        self.q = d["q"].casefold()
        self.start = (d["page"] - 1) * d["limit"]
        self.items = []
        self.count = 0

    def accept(self, v):
        d = self.d
        if (
            d.get("currency", v["currency"]) != v["currency"]
            or d.get("event", v["event"]) != v["event"]
            or d["inferred"]
            and not v["inferred"]
            or "account" in d
            and all(r["account"] != d["account"] for r in v["lines"])
            or self.q
            and not any(
                self.q in v.get(k, "").casefold()
                for k in (
                    "id",
                    "job",
                    "party",
                    "transfer",
                    "number",
                    "reference",
                    "item",
                    "correction",
                )
            )
        ):
            return
        if self.start <= self.count < self.start + d["limit"]:
            self.items.append(v)
        self.count += 1


def workbook(req, data, rows, review):
    en = int(req.query_params.get("lang") == "en")
    status = review.number if review else ("未锁期间", "Open period")[en]
    after = data["after"] or ("起始", "Beginning")[en]
    caption = f"{req.workspace.name} · {status} · ({after}, {data['through']}] · {data['digest']}"

    def balances():
        for book in data["books"]:
            for row in book["accounts"]:
                begin = Decimal(row["opening"])
                end = Decimal(row["closing"])
                yield [
                    book["currency"],
                    journal.ACCOUNTS[row["account"]][en],
                    max(begin, 0),
                    max(-begin, 0),
                    Decimal(row["debit"]),
                    Decimal(row["credit"]),
                    max(end, 0),
                    max(-end, 0),
                ]

    def lines():
        for row in rows:
            for item in row["lines"]:
                yield [
                    row["day"],
                    row["id"],
                    EVENTS[row["event"]][en],
                    row["direction"],
                    row["currency"],
                    journal.ACCOUNTS[item["account"]][en],
                    Decimal(item["debit"]),
                    Decimal(item["credit"]),
                    row["party"],
                    row["job"],
                    row["number"],
                    row.get("item", ""),
                    row["reference"],
                    row.get("correction", ""),
                    row.get("transfer", ""),
                    ("推定", "Inferred")[en] if row["inferred"] else "",
                ]

    def table(title, fields, items):
        return (title[en], caption, [(s.split("|")[en], 23) for s in fields], items)

    if data["lines"] > 1048574:
        raise ValidationError("业务账分录超过单表容量，请分期核对。")
    return export(
        "freight-register-" + data["through"],
        [
            table(
                ("原币汇总", "Currency totals"),
                ["币种|Currency", "凭证数|Vouchers", "本期借方|Debits", "本期贷方|Credits"],
                (
                    [b["currency"], b["count"], Decimal(b["debit"]), Decimal(b["credit"])]
                    for b in data["books"]
                ),
            ),
            table(
                ("科目余额", "Balances"),
                [
                    "币种|Currency",
                    "业务科目|Account",
                    "期初借方|Opening debit",
                    "期初贷方|Opening credit",
                    "本期借方|Debits",
                    "本期贷方|Credits",
                    "期末借方|Closing debit",
                    "期末贷方|Closing credit",
                ],
                balances(),
            ),
            table(
                ("凭证明细", "Journal"),
                [
                    "业务日|Date",
                    "凭证号|Voucher",
                    "事项|Event",
                    "方向|Side",
                    "币种|Currency",
                    "业务科目|Account",
                    "借方|Debit",
                    "贷方|Credit",
                    "往来单位|Party",
                    "单票号|Shipment",
                    "费用或申请号|Charge or request",
                    "项目|Service",
                    "凭据|Reference",
                    "更正单号|Credit note",
                    "流水号|Transfer",
                    "日期说明|Dating",
                ],
                lines(),
            ),
        ],
    )


class Periods(ReadRecords):
    queryset = PeriodReview.objects.select_related(
        "applicant__user", "reviewer__user", "previous", "target"
    )
    serializer_class = Review
    write_roles = FINANCE
    filters = {"state": "state", "operation": "operation"}
    search_fields = ("number",)

    def get_queryset(self):
        require(self.request, (*FINANCE, Role.AUDITOR))
        return super().get_queryset()

    def create(self, request):
        return Response(self.get_serializer(closing.submit(request)).data, status=201)

    @action(detail=True, methods=["post"])
    def decide(self, request, pk=None):
        row = self.get_object()
        closing.decide(request, row)
        return self.saved(row)

    @action(detail=False, methods=["get"])
    @consistent_read
    def current(self, request):
        require(request, (*FINANCE, Role.AUDITOR))
        return self.render_period(request, None)

    @consistent_read
    def retrieve(self, request, pk=None):
        return self.render_period(request, self.get_object())

    def render_period(self, request, row):
        ws = request.workspace
        form = Selection(data=request.query_params)
        form.is_valid(raise_exception=True)
        selection = form.validated_data
        results = Results(selection)
        active = lock.active(ws).first()
        through = row.through if row else selection["through"]
        if row:
            closing.verify(ws, row, results.accept)
            report = row.summary
        else:
            if not active or active.through != through:
                closing.window(active, through)
            report = closing.report(ws, active, through, accept=results.accept)
        if request.query_params.get("export") == "1":
            if request.query_params.get("digest") != report["digest"]:
                raise Conflict("期间数据已变化，请重新核对业务账。")
            rows = (
                closing.pages(row)
                if row
                else journal.vouchers(ws, active.through if active else None, through)
            )
            return workbook(request, report, rows, row)
        pending = closing.pending(ws)
        warnings = (
            closing.blockers(ws, through)
            if not row or (row.operation == "close" and row.state == "pending")
            else None
        )
        can_apply = request.member.role in FINANCE and not pending
        return Response(
            dict(
                summary=report,
                review=self.get_serializer(row).data if row else None,
                active=brief(active),
                pending=brief(pending),
                blockers=warnings,
                can_submit=bool(
                    can_apply
                    and not row
                    and not warnings["count"]
                    and (not active or active.through < through)
                ),
                can_reopen=bool(can_apply and active and row and row.pk == active.pk),
                count=results.count,
                results=results.items,
                limit=selection["limit"],
                page=selection["page"],
            )
        )
