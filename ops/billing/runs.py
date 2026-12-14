# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Plan an invoice run from the same charge reservations as a single freight bill."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import F, Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ..access import COMMERCIAL, FINANCE, Conflict, Scoped, next_number, record_event, require
from ..models import Membership
from ..money import formatted, require_amount
from ..report_read import consistent_read
from . import receivables as ar
from .models import BillLine, FreightBill, ReceivableRun
from .service import draft, submit
from .snapshot import line_data, totals


class Chosen(serializers.Serializer):
    id = serializers.IntegerField(min_value=1, max_value=ar.MAX_CHARGE)
    tax = serializers.DecimalField(17, 3, min_value=Decimal(0), default=Decimal(0))


class Run(serializers.Serializer):
    scope = ar.Scope()
    token = serializers.RegexField("^[a-f0-9]{64}$")
    items = Chosen(many=True, max_length=ar.MAX_PAGE_LINES, allow_empty=False)
    submit = serializers.BooleanField()
    digest = serializers.RegexField("^[a-f0-9]{64}$", required=False)
    evidence = serializers.CharField(max_length=300, required=False)
    checked = serializers.BooleanField(default=False)

    def validate_items(self, rows):
        obj = {item["id"]: item["tax"] for item in rows}
        if len(obj) != len(rows):
            raise ValidationError("同一费用不能重复入账。")
        return obj


def preview(req, form):
    data = form.validated_data
    candidates = ar.gather(req, data["scope"])
    return summarize(req, data, candidates)


def summarize(req, data, candidates):
    selected = data["items"]
    if data["token"] != candidates["token"]:
        raise Conflict("制单范围、费用、运输或抬头资料已变化，请刷新清单。")
    amounts = defaultdict(lambda: [Decimal(0), Decimal(0)])
    picked = set()

    def balance(code, gross, tax):
        return dict(
            currency=code,
            amount=formatted(gross, code),
            tax=formatted(tax, code),
            net=formatted(gross - tax, code),
        )

    docs = []
    jobs = set()
    for group in candidates["documents"]:
        rows = []
        currency = group["currency"]
        gross = tax = Decimal(0)
        for row in group["rows"]:
            key = row["id"]
            if key not in selected:
                continue
            amount = Decimal(row["amount"])
            included = require_amount(selected[key], currency, positive=False)
            if included > amount:
                raise ValidationError("请核对内含税额，每行不得超过该行应收金额。")
            rows.append(dict(row, tax=formatted(included, currency)))
            picked.add(key)
            jobs.add(row["shipment"]["id"])
            gross += amount
            tax += included
        if rows:
            amounts[currency][0] += gross
            amounts[currency][1] += tax
            docs.append(dict(group, rows=rows, **balance(currency, gross, tax)))
    if picked != set(selected):
        raise Conflict("有费用不在当前可选范围，请刷新清单。")
    if len(docs) > 30:
        raise ValidationError("一次最多准备 30 张账单，请减少所选费用或按往来方分批办理。")
    reviewers = (
        Membership.objects.filter(
            workspace=req.workspace, active=True, user__is_active=True, role__in=FINANCE
        )
        .exclude(pk=req.member.pk)
        .count()
    )
    result = dict(
        token=data["token"],
        scope=candidates["scope"],
        office=candidates["office"],
        reviewers=reviewers,
        submit=data["submit"],
        lines=len(picked),
        jobs=len(jobs),
        remaining=candidates["count"] - len(picked),
        blocked_on_page=len(candidates["blocked"]),
        documents=docs,
        totals=[balance(k, *v) for k, v in sorted(amounts.items())],
    )
    result["digest"] = ar.signature(result)
    return result


def enqueue(req, form):
    data = form.validated_data
    if not req.headers.get("Idempotency-Key"):
        raise ValidationError("请使用有效请求标识确认批量制单。")
    if not data.get("evidence") or (data["submit"] and not data["checked"]):
        raise ValidationError("请记录批量制单依据，送审前需核实抬头、金额、内含税与账期。")
    plan = preview(req, form)
    if plan["digest"] != data.get("digest"):
        raise Conflict("制单预览已变化，请重新预览后确认。")
    run = materialize(req, plan, data["evidence"], data["checked"])
    return dict(id=run.pk, number=run.number, bills=run.bills_count, lines=run.lines_count)


def materialize(req, plan, evidence, checked):
    """Save an already re-evaluated plan in the current office transaction."""
    info = plan["scope"]
    ws = req.workspace
    run = ReceivableRun.objects.create(
        workspace=ws,
        number=next_number(ws, "BR"),
        actor=req.member,
        cutoff=info["cutoff"],
        issue_on=info["issue_on"],
        submitted=plan["submit"],
        evidence=evidence,
        criteria=info,
        bills_count=len(plan["documents"]),
        lines_count=plan["lines"],
        totals=plan["totals"],
        digest=plan["digest"],
        snapshot=dict(
            office=plan["office"],
            reviewers=plan["reviewers"],
            remaining=plan["remaining"],
            original=[],
            operator=req.user.username,
            checked=checked,
            page_token=plan["token"],
        ),
    )
    bills = []
    for document in plan["documents"]:
        bill = draft(
            req,
            run=run,
            payload=dict(
                issue_on=run.issue_on,
                due_on=document["due_on"],
                address=document["address"],
                submit=False,
                lines=[
                    dict(charge=r["id"], version=r["version"], amount=r["amount"], tax=r["tax"])
                    for r in document["rows"]
                ],
            ),
        )
        bills.append(bill)
        run.snapshot["original"].append(
            dict(
                id=bill.pk,
                number=bill.number,
                **{k: v for k, v in document.items() if k not in ("rows", "key")},
                count=len(document["rows"]),
                jobs=len({r["shipment"]["id"] for r in document["rows"]}),
            )
        )
        record_event(req, bill, "bill_run", run=run.number, run_id=run.pk, edition=1)
    run.save(update_fields=["snapshot"])
    if run.submitted:
        for bill in bills:
            submit(req, bill)
    record_event(
        req,
        run,
        "submit" if run.submitted else "draft",
        digest=run.digest,
        checked=checked,
        bills=run.bills_count,
        lines=run.lines_count,
        totals=run.totals,
    )
    return run


def header(run):
    return dict(
        id=run.pk,
        number=run.number,
        actor=run.actor.user.username,
        issue_on=run.issue_on,
        cutoff=run.cutoff,
        created_at=run.created_at,
        submitted=run.submitted,
        bills=run.bills_count,
        lines=run.lines_count,
        totals=run.totals,
        evidence=run.evidence,
    )


def inspect(run, req=None):
    proposal = None
    if req is not None and run.criteria.get("brief"):
        from ..decisions.visibility import visible

        proposal = visible(req).filter(run=run).values("id", "number").first()
    lines = (
        BillLine.objects.filter(edition=F("bill__edition"))
        .select_related("charge__shipment__consol")
        .prefetch_related("charge__payments")
    )
    bills = run.bills.filter(workspace=run.workspace).prefetch_related(
        Prefetch("lines", lines, to_attr="latest")
    )
    current = {}
    for bill in bills:
        values = [
            line_data(line, bill.currency, actual=bill.state != "cancelled") for line in bill.latest
        ]
        current[bill.pk] = dict(
            edition=bill.edition,
            state=bill.state,
            due_on=bill.due_on,
            **totals(values, bill.currency),
        )
    return dict(
        **header(run),
        proposal=proposal,
        advised=bool(run.criteria.get("brief")),
        scope={k: v for k, v in run.criteria.items() if k != "brief"},
        digest=run.digest,
        checked=run.snapshot["checked"],
        office=run.snapshot["office"],
        remaining=run.snapshot["remaining"],
        documents=[
            dict(original, latest=current[original["id"]]) for original in run.snapshot["original"]
        ],
    )


def parse(schema, data):
    form = schema(data=data)
    form.is_valid(raise_exception=True)
    return form


class Pick(Scoped, APIView):
    @consistent_read
    def get(self, request):
        require(request, FINANCE)
        return Response(ar.gather(request, parse(ar.Scope, request.query_params).validated_data))


class Preview(Scoped, APIView):
    readonly_post = True

    @consistent_read
    def post(self, request):
        require(request, FINANCE)
        return Response(preview(request, parse(Run, request.data)))


class History(serializers.Serializer):
    q = serializers.CharField(max_length=120, allow_blank=True, default="")
    page = serializers.IntegerField(min_value=1, max_value=1000000, default=1)


class Runs(Scoped, APIView):
    write_roles = FINANCE
    commercial_only = True

    def post(self, request):
        return Response(enqueue(request, parse(Run, request.data)), status=201)

    @consistent_read
    def get(self, request, pk=None):
        require(request, COMMERCIAL)
        entries = (
            ReceivableRun.objects.filter(workspace=request.workspace)
            .select_related("actor__user")
            .order_by("-pk")
        )
        if pk is not None:
            return Response(inspect(get_object_or_404(entries, pk=pk), request))
        opts = parse(History, request.query_params).validated_data
        if q := opts["q"]:
            bills = FreightBill.objects.filter(
                workspace=request.workspace, run_id__isnull=False
            ).filter(Q(number__icontains=q) | Q(party__icontains=q) | Q(reference__icontains=q))
            entries = entries.filter(
                Q(number__icontains=q) | Q(evidence__icontains=q) | Q(pk__in=bills.values("run_id"))
            )
        start = (opts["page"] - 1) * 30
        return Response(
            dict(
                count=entries.count(),
                results=[header(run) for run in entries[start : start + 30].defer("snapshot")],
            )
        )
