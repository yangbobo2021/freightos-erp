# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Record a real outbound request and supplier evidence. Nothing here dispatches messages."""

import hashlib
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError

from .. import pricing
from ..access import Conflict, next_number, record_event, revise, scoped
from ..application.clarify import REQUIRED
from ..directory.references import resolve
from ..files import limited, parse_email, read_file
from ..foundation.fingerprints import native
from ..models import CURRENCIES
from ..movement import Basis
from ..sales import offers
from . import actions, purchase
from .models import BidDocument, BidSelection, SupplierBid


class Party(s.Serializer):
    id = s.IntegerField(min_value=1)
    version = s.IntegerField(min_value=1)


class Enquire(actions.WithReason):
    supplier = s.CharField(max_length=100)
    party = Party(required=False)
    channel = s.ChoiceField(choices=offers.CHANNELS)
    service = s.CharField(max_length=200)
    due_at = s.DateTimeField()


class Request(actions.WithReason):
    bid = s.IntegerField(min_value=1, max_value=2**63 - 1)


class Extra(s.Serializer):
    item = s.CharField(max_length=100)
    basis = s.ChoiceField(choices=("unit", "job", "freight"))
    buy = s.DecimalField(13, 3, min_value=Decimal("0.001"))


class Rate(s.Serializer):
    currency = s.ChoiceField(choices=CURRENCIES)
    carrier = s.CharField(max_length=100)
    rate_basis = s.ChoiceField(choices=Basis.choices)
    buy = s.DecimalField(13, 3, min_value=Decimal("0.001"))
    minimum_buy = s.DecimalField(13, 3, default=Decimal("0"), min_value=Decimal("0"))
    increment = s.DecimalField(7, 3, default=Decimal("1"), min_value=Decimal("0.001"))
    divisor = s.IntegerField(min_value=1, max_value=1000000, default=6000)
    valid_until = s.DateField()
    transit_days = s.IntegerField(min_value=1, max_value=365)
    extras = Extra(many=True, default=list, max_length=30)
    conditions = s.CharField(max_length=600, allow_blank=True, default="")


class Reply(Request):
    status = s.ChoiceField(choices=("priced", "declined"))
    terms = Rate(required=False)


class Select(Request):
    sell = s.DecimalField(13, 3, min_value=Decimal("0.001"))
    minimum_sell = s.DecimalField(13, 3, default=Decimal("0"), min_value=Decimal("0"))
    valid_until = s.DateField()
    customer_terms = s.CharField(max_length=1500)
    revision_of = s.IntegerField(min_value=1, required=False)


def target(req, item, pk):
    bid = scoped(req, SupplierBid, pk)
    if bid.enquiry_id != item.pk:
        raise Conflict("请选择当前询价中的供应商记录。")
    return bid


def request_price(req, item):
    case, data = actions.checked(req, item, Enquire)
    if not (
        item.reviewed_by_id
        and item.customer_id
        and item.customer.active
        and all(item.fields.get(k) for k in REQUIRED)
    ):
        raise ValidationError("请先核对客户、路线、品名、货类、装载单元及数量。")
    party = resolve(req, "carrier", data.pop("party")) if "party" in data else {}
    if party and party["name"] != data["supplier"]:
        raise Conflict("单位或货品资料已变更，请重新选择。")
    if any(
        b.status == "pending"
        and purchase.matches(b, item)
        and b.supplier.casefold() == data["supplier"].casefold()
        and b.service.casefold() == data["service"].casefold()
        for b in item.orders
    ):
        raise Conflict("同一供应商和服务范围已有待回复的询价。")
    due = actions.date_check(data.pop("due_at"))
    bid = SupplierBid.objects.create(
        workspace=req.workspace,
        number=next_number(req.workspace, "SR"),
        enquiry=item,
        edition=item.edition,
        requester=req.member,
        cargo=purchase.requirement(item),
        party=party,
        due_at=due,
        request_proof=data.pop("evidence"),
        **data,
    )
    revise(case)
    actions.log(
        req,
        item,
        "source",
        bid.request_proof,
        bid=bid.number,
        supplier=bid.supplier,
        service=bid.service,
        due_at=due,
    )
    return dict(bid=bid.pk, reference=bid.number)


def reply(req, item):
    case, data = actions.checked(req, item, Reply)
    bid = target(req, item, data["bid"])
    if bid.status != "pending":
        raise Conflict()
    terms = data.get("terms", {})
    if bool(terms) != (data["status"] == "priced"):
        raise ValidationError("请提供完整回价，拒绝时请移除价格。")
    if terms:
        terms["extras"] = pricing.normalize_lines(
            [
                dict(x, currency=terms["currency"], party=bid.supplier, sell="0")
                for x in terms["extras"]
            ]
        )
        bid.terms = dict(Rate(terms).data, extras=terms["extras"])
        calculation = purchase.amount(bid)
        if Decimal(calculation["base"]) <= 0:
            raise ValidationError("实际运费收付均须大于零。")
        bid.terms.update(**calculation)
    revise(
        bid,
        status=data["status"],
        responded_at=timezone.now(),
        received_by=req.member,
        response_proof=data["evidence"],
    )
    revise(case)
    actions.log(
        req,
        item,
        "supplier_reply",
        data["evidence"],
        bid=bid.number,
        status=bid.status,
        currency=bid.terms.get("currency"),
        cost=bid.terms.get("total"),
    )


def withdraw(req, item):
    case, data = actions.checked(req, item, Request)
    bid = target(req, item, data["bid"])
    if (
        bid.status not in ("priced", "pending")
        or bid.selections.exclude(quote__state="void").exists()
    ):
        raise Conflict("请先作废引用回价的有效报价，或核对询价是否已结束。")
    revise(bid, status="withdrawn", withdrawn=data["evidence"])
    revise(case)
    actions.log(req, item, "withdraw_bid", data["evidence"], bid=bid.number)


def select(req, item):
    from ..commercial import QuoteSerializer, register_quote

    case, data = actions.checked(req, item, Select)
    bid = target(req, item, data["bid"])
    today = timezone.localdate()
    if (
        purchase.unavailable(bid, item, today)
        or data["valid_until"].isoformat() > bid.terms["valid_until"]
    ):
        raise Conflict("回价依据、成本或可用时效已改变，请重新核价。")
    if bid.selections.exclude(quote__state="void").exists():
        raise Conflict("此回价已有在办报价，请从原报价继续。")
    c, t = bid.cargo, bid.terms
    if purchase.amount(bid)["total"] != t["total"]:
        raise Conflict("报价复算结果与预览不一致。")
    revisions = [
        q
        for q in item.alternatives
        if q.state == "void"
        and getattr(q, "publication", None)
        and q.publication.status == "change"
        and not q.publication.abandoned_at
        and not hasattr(q, "successor")
    ]
    revision = {}
    if revisions or data.get("revision_of"):
        previous = next((q for q in revisions if q.pk == data.get("revision_of")), None)
        if not previous:
            raise Conflict("请选择尚未改报的客户改价请求。")
        revision = dict(revision_of=previous.pk, revision_version=previous.version)
    values = {
        **{k: c[k] for k in (*REQUIRED, "ready_on", "weight", "volume") if k in c},
        **{k: t[k] for k in ("currency", "carrier", "buy", "minimum_buy", "increment", "divisor")},
        **{k: data[k] for k in ("sell", "valid_until", "minimum_sell", "customer_terms")},
        **revision,
        "enquiry": item.pk,
        "enquiry_version": item.version,
        "customer": item.customer_id,
        "basis": t["rate_basis"],
        "estimated_on": purchase.window(bid, today)[0],
        "surcharges": t["extras"],
    }
    values.update(sell=str(data["sell"]), minimum_sell=str(data["minimum_sell"]))
    form = QuoteSerializer(data=native(values), context={"request": req})
    form.is_valid(raise_exception=True)
    q = register_quote(req, form)
    basis = purchase.snapshot(q)
    if basis["total"] != t["total"]:
        raise Conflict("报价复算结果与预览不一致。")
    BidSelection.objects.create(
        workspace=req.workspace,
        bid=bid,
        quote=q,
        actor=req.member,
        reason=data["evidence"],
        procurement=basis,
    )
    revise(case)
    actions.log(
        req,
        item,
        "select",
        data["evidence"],
        bid=bid.number,
        quote=q.number,
        totals=pricing.totals(q),
    )
    record_event(
        req, q, "source_bid", bid=bid.number, proof=bid.response_proof, reason=data["evidence"]
    )
    return dict(quote=q.pk, quote_number=q.number, totals=pricing.totals(q))


def attach(req, item):
    if set(req.FILES) != {"file"} or len(req.FILES.getlist("file")) != 1:
        raise ValidationError("请在文件栏上传原件。")
    case, data = actions.checked(req, item, Request)
    bid = target(req, item, data["bid"])
    upload = req.FILES["file"]
    raw = limited(upload)
    if upload.name.lower().endswith(".eml"):
        parse_email(raw)
        file = dict(
            filename=upload.name[:200],
            mime="message/rfc822",
            checksum=hashlib.sha256(raw).hexdigest(),
            data=raw,
        )
    else:
        file = read_file(upload.name, raw)
        file.pop("text")
    if bid.documents.filter(checksum=file["checksum"]).exists():
        raise Conflict("此供应商凭据已经登记。")
    doc = BidDocument.objects.create(workspace=req.workspace, bid=bid, actor=req.member, **file)
    revise(case)
    actions.log(
        req,
        item,
        "supplier_file",
        data["evidence"],
        bid=bid.number,
        filename=doc.filename,
        checksum=doc.checksum,
    )
    return dict(document=doc.pk)
