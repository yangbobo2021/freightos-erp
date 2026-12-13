# SPDX-FileCopyrightText: 2026 yangbobo2021
from decimal import Decimal

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import FINANCE, Conflict, Scoped, require
from ..models import CURRENCIES, Role
from ..records import Pagination
from ..report_read import consistent_read
from ..reportbook import export
from .cashflow import BANDS, criteria, forecast

METHODS = {
    "terms": ("账单到期日", "Invoice terms"),
    "history": ("历史结清中位数", "Historical median"),
    "promise": ("付款承诺", "Promise"),
    "missed": ("承诺逾期", "Missed promise"),
    "payment": ("已批付款", "Approved payment"),
    "advance": ("已批预款", "Approved advance"),
    "refund": ("已批退款", "Approved refund"),
    "hold": ("暂停核销", "On hold"),
    "expired": ("原计划已过期", "Past plan date"),
    "pending": ("等待复核", "Pending review"),
    "check": ("余额待核对", "Reconcile"),
    "overdue": ("账期已过", "Past due"),
}
LABELS = {
    "window": ("期间内", "In period"),
    "later": ("以后", "Later"),
    "unknown": ("待确认", "Unscheduled"),
    "held": ("暂停", "Held"),
}


class Filter(serializers.Serializer):
    focus = serializers.ChoiceField(choices=CURRENCIES, required=False)
    side = serializers.ChoiceField(choices=["AR", "AP"], required=False)
    band = serializers.ChoiceField(choices=BANDS, required=False)
    on = serializers.DateField(required=False)


def select(rows, params):
    form = Filter(data=params)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    return [
        r
        for r in rows
        if all(
            key not in d or r[col] == str(d[key])
            for key, col in (
                ("focus", "currency"),
                ("side", "direction"),
                ("band", "band"),
                ("on", "scheduled"),
            )
        )
    ]


def workbook(req, data):
    idx = int(req.query_params.get("lang") == "en")

    def t(zh, en):
        return en if idx else zh

    scope = data["scope"]
    caption = " · ".join(
        (
            data["office"],
            data["as_of"],
            data["through"],
            data["zone"],
            scope["basis"],
            scope.get("q", "") or "*",
            scope.get("currency", "*"),
            data["method"],
            data["digest"],
        )
    )

    def table(name, columns, rows):
        return (name, caption, [(t(zh, en), width) for zh, en, width in columns], rows)

    def cash(x):
        return (Decimal(x["AR"]), Decimal(x["AP"]), Decimal(x["net"]), x["count"])

    code = ("币种", "Currency", 12)
    common = [
        ("收款", "Incoming", 19),
        ("付款", "Outgoing", 19),
        ("净流入", "Net flow", 19),
        ("条数", "Lines", 10),
    ]
    groups = data["totals"]
    summary = table(
        t("分币汇总", "Summary"),
        [code, ("范围", "Bucket", 20), *common],
        (
            (g["currency"], LABELS[k][idx], *cash(x))
            for g in groups
            for k, x in g["buckets"].items()
        ),
    )
    calendar = table(
        t("收付日历", "Daily"),
        [code, ("日期", "Day", 16), *common, ("累计净流入", "Cumulative", 19)],
        (
            (g["currency"], x["date"], *cash(x), Decimal(x["cumulative"]))
            for g in groups
            for x in g["daily"]
        ),
    )

    def facts():
        for r in data["results"]:
            sample = r["sample"] or {}
            yield (
                r["currency"],
                r["direction"],
                r["party"],
                LABELS[r["band"]][idx],
                Decimal(r["amount"]),
                r["scheduled"],
                r["due"],
                r["planned"],
                METHODS[r["method"]][idx],
                r["invoice"],
                r["number"],
                r["job"],
                r["item"],
                r["order_number"],
                r["promise_number"],
                sample.get("sample"),
                sample.get("settled"),
                sample.get("censored"),
                sample.get("age"),
                sample.get("median"),
            )

    detail = table(
        t("全部明细", "All items"),
        [
            code,
            ("方向", "Side", 10),
            ("单位", "Account", 34),
            ("范围", "Bucket", 18),
            ("原币金额", "Amount", 20),
            ("预计日", "Expected", 16),
            ("到期日", "Due", 16),
            ("承诺或计划日", "Promised / plan", 20),
            ("依据", "Basis", 28),
            ("账单", "Invoice", 24),
            ("记录号", "Record", 22),
            ("单票", "Job", 20),
            ("项目", "Item", 30),
            ("资金申请", "Request", 21),
            ("承诺编号", "Promise", 21),
            ("历史样本", "Sample", 14),
            ("已结清", "Settled", 14),
            ("未结清", "Open", 14),
            ("逾期天数", "Age", 12),
            ("延迟中位数", "Median lag", 16),
        ],
        facts(),
    )
    return export("Cash-" + data["as_of"] + "-" + data["digest"][:10], [summary, calendar, detail])


class CashFlow(Scoped, APIView):
    commercial_only = True

    def get(self, request):
        require(request, (*FINANCE, Role.AUDITOR))
        params = request.query_params
        report = consistent_read(forecast)(request.workspace, criteria(params))
        digest = params.get("digest")
        download = params.get("export") == "1"
        if (download or digest) and digest != report["digest"]:
            raise Conflict("预测依据已变化，请刷新后核对。")
        if download:
            return workbook(request, report)
        page = Pagination()
        selected = params.copy()
        if params.get("pick") == "1":
            units = [r["currency"] for r in report["totals"]]
            unit = next(
                (
                    c
                    for c in (params.get("focus"), request.workspace.base_currency, *units)
                    if c in units
                ),
                None,
            )
            if unit:
                selected["focus"] = unit
            report["focus"] = unit
        rows = select(report["results"], selected)
        report["count"] = len(rows)
        report["results"] = page.paginate_queryset(rows, request)
        return Response(report)
