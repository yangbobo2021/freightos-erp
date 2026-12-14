# SPDX-FileCopyrightText: 2026 yangbobo2021
import re

from django.utils import timezone

from ..access import LEADS, record_event, revise
from ..boards.base import Board, command, external, group, link, note, page, register, stamp, state
from ..boards.forms import Lookup, airport, code, count, day, proof, ref, text
from ..models import Consol, Customer, Stage
from . import disclosure
from .common import CONTROL, demand, lane
from .guards import waybill_code
from .models import AirCredential, Waybill


def selectable(q, req, obj):
    return q.filter(mode="air").exclude(
        airfiles__state__in=["open", "reconciled", "released", "completed"]
    )


MASTERS = Lookup(
    Consol,
    ("number", "carrier", "mbl", "voyage", "origin", "destination"),
    lambda c: f"{c.number} · {c.mbl or c.carrier} · {lane(c.origin, c.destination)} · {c.voyage}",
    selectable,
)


@register
class Waybills(Board):
    slug = "waybills"
    module = "air"
    title = "主单号库|AWB stock"
    noun = "主单号|AWB number"
    subtitle = "按承运人入库、领用和作废号码|Register, allocate and void carrier number ranges"
    model = Waybill
    select = ("consol", "issued_by__user")
    order = ("state", "code")
    search = ("code", "carrier", "supply", "consol__number")
    filters = {"consol": "consol_id"}
    states = {"available": "可领用|Available", "issued": "已领用|Issued", "void": "已作废|Void"}
    columns = (
        "主单号|AWB",
        "承运人|Carrier",
        "号段凭据|Allocation",
        "状态|Status",
        "集运|Consol",
        "领用时间|Issued",
    )

    def row(self, r):
        return [
            link(r, self.slug, "code"),
            r.carrier,
            r.supply,
            state(r.state, self.states),
            external(r.consol, "consols") if r.consol else "",
            stamp(r.issued_at),
        ]

    def overview(self, query):
        return page(
            metrics=[(label, query.filter(state=k).count()) for k, label in self.states.items()]
        )

    def display(self, r):
        return page(
            group(
                "号码分配|Assignment",
                [
                    ("承运人|Carrier", r.carrier),
                    ("号段凭据|Allocation", r.supply),
                    ("集运主单|Consol", external(r.consol, "consols") if r.consol else ""),
                    ("领用时间|Issued", stamp(r.issued_at)),
                    ("领用人|Issued by", r.issued_by.user.username if r.issued_by else ""),
                    ("领用凭据|Issue evidence", r.evidence),
                    ("作废记录|Void reason", r.cancelled),
                ],
            ),
            notes=[note("外部预报单号|External waybill")] if r.external else [],
        )

    @command(
        "new",
        "登记号段|Add AWB range",
        (
            text("carrier", "承运人|Carrier", 100),
            code("prefix", "三位前缀|Three-digit prefix", 3),
            count("start", "起始顺号（不含校验位）|Starting serial, no check digit", 0, 9999999),
            count("quantity", "数量|Quantity", 1, 500, default=1),
            text("supply", "分配凭据|Allocation reference", 160),
        ),
        create=True,
        style="primary",
        help="只登记已获分配的号码。系统补足七位顺号并生成校验位。|Use allocated numbers only. Seven-digit serials and check digits are computed.",
    )
    def receive(self, obj, data):
        prefix = data.pop("prefix")
        start = data.pop("start")
        end = start + data.pop("quantity")
        demand(
            re.fullmatch(r"[0-9]{3}", prefix) and end <= 10000000,
            "请核对三位数字前缀和七位顺号范围。",
        )
        codes = [waybill_code(prefix, k) for k in range(start, end)]
        demand(
            not self.query().filter(code__in=codes).exists()
            and not Consol.objects.filter(workspace=self.ws, mbl__in=codes).exists(),
            "号段包含已登记、使用或作废的号码，未写入。",
        )
        Waybill.objects.bulk_create(Waybill(workspace=self.ws, code=key, **data) for key in codes)
        first = self.query().get(code=codes[0])
        record_event(
            self.req,
            first,
            "register_range",
            first.code,
            start=first.code,
            end=codes[-1],
            count=len(codes),
            **data,
        )
        return first

    @command(
        "issue",
        "领用号码|Assign AWB",
        (ref("consol", "空运集运|Air consol", MASTERS), proof("领用依据|Issue evidence")),
        when=lambda r: r.state == "available",
        style="primary",
    )
    def issue(self, r, d):
        c = d["consol"]
        demand(
            not c.mbl and c.carrier.casefold() == r.carrier.casefold(),
            "请使用同一承运人且未填主单号的空运集运。",
        )
        demand(
            not c.shipments.filter(milestones__stage=Stage.DEPARTED).exists(),
            "已启运，不能追加领用。",
        )
        revise(c, mbl=r.code)
        revise(
            r,
            state="issued",
            consol=c,
            issued_at=timezone.now(),
            issued_by=self.req.member,
            evidence=d["evidence"],
        )
        record_event(self.req, c, "assign_awb", awb=r.code, evidence=d["evidence"])

    @command(
        "void",
        "作废号码|Void serial",
        (proof("作废原因|Reason"),),
        when=lambda r: r.state != "void",
        style="danger",
        roles=LEADS,
    )
    def void(self, r, d):
        if r.consol:
            c = r.consol
            demand(
                not c.airfiles.exclude(state="cancelled").exists()
                and not c.shipments.filter(milestones__stage=Stage.DEPARTED).exists(),
                "存在有效航空档案或已启运，不能作废。",
            )
            demand(c.mbl == r.code, "主单号关联已变更。")
            revise(c, mbl="")
            record_event(self.req, c, "void_awb", awb=r.code, evidence=d["evidence"])
        revise(r, state="void", cancelled=d["evidence"])


@register
class Credentials(Board):
    module = "air"
    slug = "air-credentials"
    title = "托运人资质|Shipper credentials"
    noun = "资质|Credential"
    subtitle = "按货主、发货人和机场复核有效期|Review shipper, account, airport and validity"
    model = AirCredential
    write = CONTROL
    states = {
        "pending": "待复核|Pending",
        "verified": "已复核|Verified",
        "withdrawn": "已撤销|Withdrawn",
    }
    select = ("customer", "reviewer__user")
    search = ("shipper", "reference", "issuer", "customer__name", "number")
    columns = (
        "编号|ID",
        "发货人|Shipper",
        "签发方|Issuer",
        "凭据|Reference",
        "失效日|Valid until",
        "状态|Review",
    )
    filters = {"customer": "customer_id"}

    def row(self, r):
        return [
            link(r, self.slug),
            r.shipper,
            r.issuer,
            r.reference,
            r.valid_until,
            state(r.state, self.states),
        ]

    def display(self, r):
        return page(
            group(
                "复核记录|Review",
                [
                    ("客户|Customer", external(r.customer, "customers", "name")),
                    ("托运人|Shipper", r.shipper),
                    ("生效日|Valid from", r.valid_from),
                    ("失效日|Valid until", r.valid_until),
                    ("限起飞机场|Airport", r.origin),
                    ("签发方|Issuer", r.issuer),
                    ("凭据|Reference", r.reference),
                    ("复核人|Reviewer", r.reviewer.user.username if r.reviewer else ""),
                    ("复核依据|Review", r.evidence),
                    ("撤销依据|Withdrawal", r.withdrawn),
                ],
            ),
            disclosure.links(self.req, r.disclosures),
            notes=[
                note(
                    "当前日期不在资质有效期间内。|Today is outside the validity period.", "warning"
                )
            ]
            if not r.valid_from <= disclosure.station_day(r.origin) <= r.valid_until
            else [],
        )

    @command(
        "new",
        "登记资质|Add credential",
        (
            ref(
                "customer",
                "客户|Customer",
                Lookup(
                    Customer,
                    ("number", "name"),
                    lambda r: f"{r.name} · {r.number}",
                    {"active": True},
                ),
            ),
            text("shipper", "完整发货人名称|Full shipper name", 180),
            text("issuer", "签发方|Issuer"),
            text("reference", "资质编号|Reference"),
            airport("origin", "适用起飞机场|Origin restriction", required=False),
            day("valid_from", "有效自|Valid from"),
            day("valid_until", "有效至|Valid until"),
        ),
        create=True,
        style="primary",
    )
    def submit(self, r, d):
        demand(d["valid_until"] >= d["valid_from"], "资质失效日早于生效日。")
        return self.add(AirCredential, "AC", **d)

    @command(
        "verify",
        "复核资质|Verify",
        (proof("人工复核依据|Human review"),),
        roles=LEADS,
        when=lambda r: r.state == "pending",
        style="primary",
    )
    def verify(self, r, d):
        demand(r.valid_until >= disclosure.station_day(r.origin), "资质已失效。")
        revise(r, state="verified", reviewer=self.req.member, evidence=d["evidence"])

    @command(
        "withdraw",
        "撤销资质|Withdraw",
        (proof("撤销原因|Reason"),),
        roles=LEADS,
        when=lambda r: r.state != "withdrawn",
        style="danger",
    )
    def withdraw(self, r, d):
        revise(r, state="withdrawn", withdrawn=d["evidence"])
        from ..controls.service import reopen_affected

        reopen_affected(self.req, r)
        disclosure.invalidate(self.req, r.disclosures, "credential_withdrawn")
