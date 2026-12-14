# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Take instructions into a live job after review by the correct desk."""

from decimal import Decimal, InvalidOperation

from django.utils import timezone

from ..access import DESK, SALES, next_number, record_event, revise
from ..boards.base import (
    Board,
    command,
    external,
    group,
    label,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import count, proof
from ..boards.freight import ensure
from ..models import Role
from ..movement import LABELS, REVIEWED, Category, Direction, Mode
from ..sales.service import related, stale
from .destinations import named
from .models import ClientAccess, FreightRequest
from .reservations import FIELDS, OPEN, SLUG, STATUS, Details, action, assert_match, checked

RESPOND = [proof("客户可见的回复|Reply visible to client", key="answer")]
REVIEW = [*RESPOND, proof("内部核对依据|Internal review evidence")]
MODES = {k: f"{v}|{LABELS[k]}" for k, v in Mode.choices}
DIRECTIONS = {k: f"{v}|{k.replace('_', ' ').title()}" for k, v in Direction.choices}
CATEGORIES = {k: f"{v}|{k.replace('_', ' ').title()}" for k, v in Category.choices}
NAMES = dict(
    mode="运输方式|Mode",
    direction="方向|Direction",
    origin="起运|Origin",
    destination="目的|Destination",
    category="货类|Category",
    goods="品名|Goods",
    equipment="装载单元|Unit",
    quantity="数量|Quantity",
    ready_on="货好|Ready",
    deliver_by="到达期限|Due",
    packages="件数|Packages",
    weight="毛重 kg|Gross kg",
    volume="体积 m³|Volume m³",
    incoterm="贸易条款|Incoterm",
    shipper="发货人|Shipper",
    consignee="收货人|Consignee",
)


def same(key, a, b):
    if key in ("weight", "volume", "quantity", "packages"):
        try:
            return Decimal(str(a)) == Decimal(str(b))
        except InvalidOperation:
            pass
    return str(a or "").strip() == str(b or "").strip()


def display(key, value):
    values = {"mode": MODES, "direction": DIRECTIONS, "category": CATEGORIES}.get(key, {})
    return label(values[value]) if value in values else value


def intake(req, r, version, evidence):
    from ..transport import ShipmentSerializer
    from ..workflow import trigger

    rights = ("booking", "quotes") if r.release_id else ("booking",)
    ensure(
        named(ClientAccess.objects.filter(workspace=req.workspace), req, r.customer, rights=rights)
        .filter(pk=r.access_id)
        .exists(),
        "客户授权已变更，请先核实。",
    )
    form = Details(data=version.cargo)
    form.is_valid(raise_exception=True)
    ensure(form.validated_data.get("deliver_by") == r.deliver_by, "委托资料校验失败，请联系货代。")
    if r.release_id:
        from ..commercial import convert

        ensure(
            r.release.portal_id == r.access_id and r.release.quote.customer_id == r.customer_id,
            "委托、联系人与报价不符。",
        )
        assert_match(r.release, version.cargo)
        return convert(req, r.release.quote, evidence, order=r)
    form = ShipmentSerializer(
        data={
            **{k: v for k, v in version.cargo.items() if k in FIELDS},
            "customer": r.customer_id,
            "owner": req.member.pk,
        },
        context={"request": req},
    )
    form.is_valid(raise_exception=True)
    job = form.save(
        workspace=req.workspace, number=next_number(req.workspace, "S"), accepted_due=r.deliver_by
    )
    record_event(req, job, "create", request_number=r.number)
    trigger(req, job, timezone.localdate())
    return job


def respond(req, r, result, answer, evidence=""):
    v = checked(r)
    job = None
    if result == "opened":
        job = intake(req, r, v, evidence)
        record_event(
            req,
            job,
            "booking_request",
            request_number=r.number,
            revision=r.revision,
            digest=v.checksum,
        )
    if v.result:
        ensure(result == "declined" and v.result == "change", "请核对委托答复。")
        revise(r, state=result, owner=req.member, withdrawal=answer)
    else:
        revise(v, answered_by=req.member, answered_at=timezone.now(), result=result, answer=answer)
        revise(r, state=result, owner=req.member, shipment=job, evidence=evidence)
    action(req, r)
    record_event(
        req,
        r,
        "booking_reply",
        revision=r.revision,
        answer=answer,
        result=result,
        shipment=job.number if job else None,
    )


@register
class BookingDesk(Board):
    slug = SLUG
    title = "客户订舱|Client bookings"
    noun = "订舱委托|Booking request"
    subtitle = "复核客户委托并建单。承运人订舱仍须单独确认。|Check customer instructions before opening a shipment. Carrier confirmation follows separately."
    module = "services"
    read = (*DESK, Role.AUDITOR)
    write = DESK
    model = FreightRequest
    select = ("access", "customer", "owner__user", "release__quote", "shipment")
    states = STATUS
    columns = (
        "委托|Order",
        "参考号|Reference",
        "客户|Customer",
        "运输|Mode",
        "线路|Lane",
        "货好|Ready",
        "关联|Source",
        "版本|Revision",
        "状态|Status",
    )
    filters = {
        "customer": "customer_id",
        "shipment": "shipment_id",
        "mode": "mode",
        "consol": "shipment__consol_id",
    }
    search = (
        "number",
        "reference",
        "customer__name",
        "access__contact",
        "release__quote__number",
        "shipment__number",
        "origin",
        "destination",
    )

    def row(self, r):
        return [
            link(r, self.slug),
            r.reference,
            r.customer.name,
            label(MODES[r.mode]),
            r.origin + " → " + r.destination,
            r.ready_on,
            r.release.quote.number if r.release_id else label("直接委托|Direct request"),
            r.revision,
            state(r.state, STATUS),
        ]

    def overview(self, q):
        waiting = q.filter(state="submitted")
        return page(
            metrics=[
                ("直接委托|Direct", waiting.filter(release=None).count()),
                ("待报价转单|To convert", waiting.exclude(release=None).count()),
                ("待客户补正|Corrections", q.filter(state="change").count()),
                (
                    "已到货好日|Ready now",
                    q.filter(state__in=OPEN, ready_on__lte=timezone.localdate()).count(),
                ),
            ]
        )

    def display(self, r):
        v = checked(r)
        quote = r.release.quote if r.release_id else None
        sections = [
            group(
                "客户委托|Booking instructions",
                [
                    ("客户|Customer", external(r.customer, "customers", "name")),
                    ("联系人|Contact", r.access.contact + " · " + r.access.username),
                    ("客户参考号|Client reference", r.reference),
                    (
                        "关联报价|Offer",
                        external(quote, "quotes")
                        if quote and self.req.member.role in SALES
                        else quote.number
                        if quote
                        else "",
                    ),
                    ("单票|Shipment", external(r.shipment, "shipments") if r.shipment_id else ""),
                    ("内部核对依据|Internal evidence", r.evidence),
                    ("终止原因|Closure", r.withdrawal),
                    ("客户原文|Instructions", v.instructions),
                ],
            )
        ]
        warnings = []
        if quote and r.state in OPEN:
            warnings.append(
                note(
                    "按已接受报价受理将办理成交并生成预估收支。|Opening against an accepted offer converts it and creates estimated charges.",
                    "warning",
                )
            )
        if v.cargo["category"] in REVIEWED:
            warnings.append(
                note("请先核对专项运输要求。|Review special handling requirements.", "warning")
            )
        prior = r.editions.filter(revision=r.revision - 1).first() if r.revision > 1 else None
        changes = []
        comparisons = []
        for k, field in NAMES.items():
            seen = v.extracted.get(k)
            old = prior.cargo.get(k) if prior else None
            verified = v.cargo.get(k)
            if seen and not same(k, seen, verified) or prior and not same(k, old, verified):
                changes.append(field)
            comparisons.append(
                [label(field), display(k, seen), display(k, old), display(k, verified)]
            )
        if changes:
            warnings.append(
                note(
                    "与提取值或前版有差异，请核对 "
                    + "、".join(k.split("|")[0] for k in changes)
                    + "|Check differences from the source or last revision in "
                    + ", ".join(k.split("|")[1] for k in changes),
                    "warning",
                )
            )
        sections.append(
            table(
                "运输资料|Transport details",
                ["字段|Field", "本次提取|Extracted", "前版|Previous", "客户提交|Confirmed"],
                comparisons,
            )
        )
        sections.append(
            table(
                "版本和答复|Versions and replies",
                [
                    "版|Rev.",
                    "收到|Received",
                    "原文|Instructions",
                    "状态|Result",
                    "对客回复|Reply",
                    "经办|By",
                    "答复时间|When",
                    "SHA-256",
                ],
                [
                    [
                        e.revision,
                        stamp(e.created_at),
                        e.instructions,
                        state(e.result or r.state, STATUS),
                        e.answer,
                        e.answered_by.user.username if e.answered_by_id else "",
                        stamp(e.answered_at),
                        e.checksum,
                    ]
                    for e in r.editions.select_related("answered_by__user")
                ],
            )
        )
        return page(
            *sections,
            notes=warnings,
            extra=dict(
                state=r.state,
                revision=r.revision,
                shipment=r.shipment_id,
                differences=[k.split("|")[0] for k in changes],
            ),
        )

    @command(
        "accept",
        "受理并建单|Open shipment",
        REVIEW,
        when=lambda r: r.state == "submitted" and not r.release_id,
        style="primary",
        help="建立待订舱单票，客户将看到受理回执。|Open a draft shipment and release the reply to the client.",
    )
    def accept(self, r, d):
        respond(self.req, r, "opened", **d)

    def versions(self, r):
        q = r.release.quote
        opp = related(q)
        result = [
            count("quote_version", "报价版本|Quote version", readonly=True, default=q.version)
        ]
        if opp:
            result.append(
                count(
                    "opportunity_version",
                    "销售机会版本|Opportunity version",
                    readonly=True,
                    default=opp.version,
                )
            )
        return result + REVIEW

    @command(
        "convert",
        "核实报价并转单|Convert quote",
        "versions",
        when=lambda r: r.state == "submitted" and r.release_id is not None,
        roles=SALES,
        style="primary",
        help="按原批准价格转单、生成预估收支并发布回执。|Use approved prices, open the shipment, create estimated charges and publish the receipt.",
    )
    def convert(self, r, d):
        stale(self.req.data, "quote_version", r.release.quote)
        respond(self.req, r, "opened", answer=d["answer"], evidence=d["evidence"])

    @command(
        "change", "退回补正|Request correction", RESPOND, when=lambda r: r.state == "submitted"
    )
    def change(self, r, d):
        respond(self.req, r, "change", **d)

    @command(
        "decline",
        "拒绝委托|Decline request",
        RESPOND,
        when=lambda r: r.state in OPEN,
        style="danger",
    )
    def decline(self, r, d):
        respond(self.req, r, "declined", **d)
