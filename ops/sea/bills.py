# SPDX-FileCopyrightText: 2026 yangbobo2021
from django.utils import timezone

from ..boards.base import external, group, label, link, note, page, register, stamp, state, table
from ..boards.forms import pair
from .bill_control import RELEASE_TYPES, TRANSPORT, Control
from .instructions import ACTIONS, BILL_PATH, BILLS, MODES, PAYMENT, basis, intact
from .models import OceanBill


def sheet(v):
    f = v.basis
    t = v.terms
    totals = f["total"]
    return [
        group(
            [f"第 {v.revision} 版 · 核对副本", f"Revision {v.revision} · Verification copy"],
            [
                ("运输单号|Reference", f["reference"]),
                ("订舱号|Booking", f["booking"]),
                ("单证|Document", label(MODES[t["kind"]])),
                ("签发机构|Issuer", t["issuer"]),
                ("正本份数|Originals", t["original_count"]),
                ("控制平台|Control platform", t["provider"]),
                ("托运人|Shipper", f["shipper"]),
                ("收货人|Consignee", f["consignee"]),
                ("通知人|Notify party", t["notify"]),
                ("签发地点|Place of issue", t["issue_place"]),
                ("承运人|Carrier", f["carrier"]),
                ("船名航次|Vessel / voyage", f["vessel"] + " · " + f["voyage"]),
                ("收货地点|Receipt", t["receipt"]),
                ("装货港|Loading", f["origin"]),
                ("卸货港|Discharge", f["destination"]),
                ("交货地点|Delivery", t["delivery"]),
                ("运费|Freight", label(PAYMENT[t["freight"]])),
                ("装载单元|Equipment", f["equipment"]),
                (
                    "合计|Total",
                    f"{totals['packages']} pcs · {totals['weight']} kg · {totals['volume']} m³",
                ),
                ("品名与条款|Goods and clauses", t["clauses"]),
            ],
        ),
        table(
            "实装申报底稿|Packed goods",
            [
                "箱号或批次|Unit",
                "封志|Seal",
                "唛头|Marks",
                "品名|Description",
                "包装|Packaging",
                "件数|Pcs",
                "毛重 kg|Weight kg",
                "体积 m³|Cube m³",
            ],
            [
                [
                    x[k]
                    for k in (
                        "code",
                        "seal",
                        "marks",
                        "goods",
                        "package_type",
                        "packages",
                        "weight",
                        "volume",
                    )
                ]
                for x in f["contents"]
            ],
        ),
    ]


def evidence(b):
    def describe(e):
        d = e.detail
        fields = [label(TRANSPORT[d["clause"]])] if "clause" in d else []
        if d.get("method"):
            fields.append(label(RELEASE_TYPES[d["method"]]))
        if d.get("purpose"):
            fields.append(
                label("改单|Amendment" if d["purpose"] == "amendment" else "提货|Delivery")
            )
        return [
            e.revision,
            label(ACTIONS[e.event]),
            stamp(e.at),
            e.actor.user.username,
            e.source,
            e.reference,
            fields[0] if fields else "",
            d.get("signed_by"),
            stamp(d.get("issued_at")),
            d.get("holder"),
            d.get("recipient"),
            d.get("originals"),
            d.get("order"),
            stamp(d.get("valid_until")),
            d.get("authority"),
            e.evidence,
        ]

    return table(
        "签发与流转轨迹|Issuance and control",
        [
            "版本|Rev",
            "事件|Event",
            "查验时间|Recorded event",
            "经办|Actor",
            "机构或平台|Authority",
            "凭证号|Receipt",
            "适用方式|Basis",
            "签发人|Signatory",
            "签发时间|Issue time",
            "原持有人|Holder",
            "受领人|Recipient",
            "正本数|Originals",
            "放货号|Order",
            "有效期|Expiry",
            "交接授权|Authority",
            "凭据|Evidence",
        ],
        [describe(e) for e in b.entries.select_related("actor__user").order_by("-pk")],
    )


FACTS = {
    "reference": "单号|Reference",
    "shipper": "发货人|Shipper",
    "consignee": "收货人|Consignee",
    "origin": "装货港|Loading",
    "destination": "卸货港|Discharge",
    "carrier": "承运人|Carrier",
    "vessel": "船名|Vessel",
    "voyage": "航次|Voyage",
    "booking": "订舱号|Booking",
    "equipment": "单元|Equipment",
    "total": "总量|Totals",
    "jobs": "单票|Shipments",
    "contents": "实装与箱封|Loads and seals",
}


def compare(form, b):
    original = form.basis
    now = basis(b.booking, b.part)

    def value(k, x):
        if k == "contents":
            return " · ".join(
                f"{r['code']} / {r['seal']} / {r['goods']} / {r['packages']}" for r in x
            )
        if k == "jobs":
            return " · ".join(f"{r['number']} / {r['goods']} / {r['packages']}" for r in x)
        if k == "total":
            return f"{x['packages']} pcs · {x['weight']} kg · {x['volume']} m³"
        return x

    diff = [
        [label(title), value(k, original[k]), value(k, now[k])]
        for k, title in FACTS.items()
        if now[k] != original[k]
    ]
    if diff:
        return table("资料变化|Changes", ["项目|Field", "底稿|Draft", "当前|Current"], diff)


@register
class Bills(Control):
    slug = BILL_PATH
    module = "ocean"
    title = "补料与提单|Shipping instructions & bills"
    subtitle = "逐版核稿、签发回执、正本交接与放货|Proofs, verified issuance, surrender and release"
    noun = "提单|Bill"
    model = OceanBill
    states = BILLS
    columns = (
        "单号|Reference",
        "范围|Scope",
        "订舱|Booking",
        "单据|Document",
        "签发方|Issuer",
        "持有人或受领人|Holder / recipient",
        "状态|State",
        "放货有效期|Expiry",
    )
    select = ("part__shipment", "booking__consol")
    search = (
        "number",
        "reference",
        "holder",
        "recipient",
        "issuer",
        "provider",
        "delivery_order",
        "booking__carrier_ref",
        "booking__number",
        "part__shipment__number",
        "entries__reference",
    )
    filters = {
        "booking": "booking_id",
        "shipment": "part__shipment_id",
        "customer": "part__shipment__customer_id",
        "consol": "booking__consol_id",
        "kind": "kind",
    }

    def headline(self, b):
        return b.reference + " · R" + str(b.revision)

    def row(self, b):
        return [
            link(b, self.slug, "reference", b.number),
            external(b.part.shipment, "shipments")
            if b.part_id
            else external(b.booking.consol, "consols"),
            link(b.booking, "ocean-bookings"),
            label(MODES[b.kind]),
            b.issuer,
            b.holder or b.recipient,
            state(b.state, BILLS),
            stamp(b.valid_until),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待复核|Review", q.filter(state="sent").count()),
                ("待补正|Correction", q.filter(state="change").count()),
                ("待签发凭据|Pending issue", q.filter(state="approved").count()),
                (
                    "放货到期|Expired",
                    q.filter(valid_until__lt=timezone.now())
                    .exclude(booking__state="closed")
                    .count(),
                ),
            ]
        )

    def display(self, b):
        versions = list(b.instructions.select_related("author__user"))
        v = versions[0]
        ok = intact(b)
        notices = []
        if not ok:
            notices.append(
                note(
                    "来源资料已经改变，请核对差异后修订。|Source details changed. Reconcile and revise.",
                    "warning",
                )
            )
        if b.valid_until and b.valid_until < timezone.now() and b.booking.state != "closed":
            notices.append(
                note(
                    "放货指令已到期。后续提货前请核对新授权。|Release expired. Verify any new authorization.",
                    "warning",
                )
            )
        meta = group(
            "交接控制|Control",
            [
                ("关联订舱|Booking", link(b.booking, "ocean-bookings")),
                ("集运主单|Master", external(b.booking.consol, "consols")),
                (
                    "范围|Scope",
                    external(b.part.shipment, "shipments") if b.part_id else label("主单|Master"),
                ),
                ("依据|Basis", v.evidence),
                ("持有人|Holder", b.holder),
                ("受领人|Recipient", b.recipient),
                ("提货指令|Delivery order", b.delivery_order),
                ("生效|Effective", stamp(b.released_at)),
                ("有效至|Valid until", stamp(b.valid_until)),
            ],
        )
        history = table(
            "制单版本|Revisions",
            ["版本|Rev", "制单人|Prepared by", "时间|At", "依据|Authority", "资料校验值|SHA-256"],
            [
                [x.revision, x.author.user.username, stamp(x.created_at), x.evidence, x.checksum]
                for x in versions
            ],
        )
        return page(
            meta,
            compare(v, b),
            *sheet(v),
            evidence(b),
            history,
            *[section for x in versions[1:] for section in sheet(x)],
            notes=notices,
            extra={
                "state": b.state,
                "revision": b.revision,
                "holder": b.holder,
                "recipient": b.recipient,
                "order": b.delivery_order,
                "reference": b.reference,
                "valid": ok,
                "basis": v.basis,
                "terms": v.terms,
                "history": [x.checksum for x in versions],
            },
            prints=[
                dict(
                    code=b.reference + " · R" + str(v.revision),
                    title=pair("运输单证核对稿 · 不可转让|Working copy · Non-negotiable"),
                    sections=sheet(v),
                    footer=pair("仅供核对，不可据以提货|Review only · Not valid for cargo release"),
                )
            ]
            if ok
            else [],
        )
