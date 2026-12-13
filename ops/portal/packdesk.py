# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Review the original packing list without giving a customer operational authority."""

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import OPERATIONS, record_event, revise
from ..boards.base import (
    Board,
    command,
    external,
    group,
    link,
    note,
    page,
    register,
    stamp,
    state,
    table,
)
from ..boards.forms import area, choice, count, proof
from ..boards.freight import ensure
from ..brokerage.service import on_job
from ..freight import CargoSerializer, verify_cargo
from ..models import Role, Stage
from ..movement import REVIEWED
from ..sales.service import stale
from . import packing as p
from .destinations import named
from .models import ClientAccess, ClientLoad

ROLES = (*OPERATIONS, Role.WAREHOUSE, Role.CUSTOMS)
RESPOND = [proof("客户可见的说明|Reply visible to client", "answer")]


def criteria(r):
    return r.shipment.stage in (Stage.DRAFT, Stage.BOOKED)


def adopt(req, job, v, clearance):
    ensure(
        not job.cargo_lines.filter(void_reason="").exists(),
        "已有货物明细，请逐行核对，避免重复转入。",
    )
    created = []
    for i, item in enumerate(v.manifest["lines"], 1):
        data = {
            k: val
            for k, val in item.items()
            if k in p.COLUMNS and k not in ("unit", "net", "marks")
        }
        if item["category"] in REVIEWED:
            data["clearance_ref"] = clearance
        data.update(
            shipment=job.pk,
            notes=f"{v.load.number} V{v.revision} · #{i} · {item['unit']} · "
            + item.get("marks", ""),
        )
        serializer = CargoSerializer(data=data, context={"request": req})
        if not serializer.is_valid():
            raise ValidationError({f"第 {i} 行": serializer.errors})
        row = serializer.save(workspace=req.workspace)
        record_event(
            req, row, "create", job.number, source=v.load.number, revision=v.revision, line=i
        )
        created.append([row.pk, row.version])
    verify_cargo(job)
    revise(job)
    on_job(req, job)
    record_event(req, job, "items", source=v.load.number, revision=v.revision, lines=created)
    return created


def accept(req, r, d):
    job = r.shipment
    p.ensure_available(job)
    stale(req.data, "job_version", job)
    ensure(
        named(
            ClientAccess.objects.filter(workspace=req.workspace),
            req,
            job.customer,
            job,
            ("track", "packing"),
        )
        .filter(pk=r.access_id)
        .exists(),
        "请重新核对客户及其装载权限。",
    )
    v = p.checked(r)
    ensure(not p.differences(job, v.manifest), "客户装箱单与单票未对齐，请核实差异或退回补正。")
    special = job.category in REVIEWED or any(
        row["category"] in REVIEWED for row in v.manifest["lines"]
    )
    ensure(not special or d["review"], "请填写专项复核依据。")
    created = adopt(req, job, v, d["review"]) if d["use"] == "adopt" else []
    approved = dict(
        shipment=p.brief(job), created=created, review=d["review"], evidence=d["evidence"]
    )
    revise(
        v,
        reviewer=req.member,
        result="accepted",
        answer=d["answer"],
        processed=timezone.now(),
        approved=approved,
    )
    revise(r, state="accepted", owner=req.member)
    p.follow(req, r)
    record_event(
        req,
        r,
        "packing_accepted",
        shipment=job.number,
        digest=v.checksum,
        revision=r.revision,
        created=created,
    )


@register
class PackDesk(Board):
    slug = p.SLUG
    title = "客户装箱单|Client packing lists"
    noun = "装载方案|Load plan"
    subtitle = "核对装载分组、件重和体积。实物装载由对应运输作业登记。|Check unit assignments and totals. Record actual loading in transport operations."
    module = "services"
    model = ClientLoad
    states = p.STATES
    read = (*ROLES, Role.SERVICE, Role.AUDITOR)
    write = ROLES
    select = ("access", "shipment__consol", "shipment__customer")
    filters = {
        "shipment": "shipment_id",
        "customer": "shipment__customer_id",
        "consol": "shipment__consol_id",
    }
    search = (
        "number",
        "access__contact",
        "shipment__number",
        "shipment__hbl",
        "shipment__reference",
        "shipment__customer__name",
    )
    columns = (
        "箱单|List",
        "单票|Shipment",
        "客户|Customer",
        "联系人|Contact",
        "目的地|Destination",
        "版本|Revision",
        "状态|Status",
    )

    def query(self):
        return super().query().filter(revision__gt=0).defer("draft")

    def row(self, r):
        return [
            link(r, self.slug),
            external(r.shipment, "shipments"),
            r.shipment.customer_name,
            r.access.contact,
            r.shipment.destination,
            r.revision,
            state(r.state, p.STATES),
        ]

    def overview(self, q):
        return page(
            metrics=[
                ("待核收|In review", q.filter(state="submitted").count()),
                ("等补正|Corrections", q.filter(state="change").count()),
                ("已核收|Accepted", q.filter(state="accepted").count()),
            ]
        )

    def display(self, r):
        job = r.shipment
        v = p.checked(r)
        manifest = v.manifest
        diff = p.differences(job, manifest)
        ok = p.active(r, v)
        totals = manifest["totals"]
        current = p.brief(job)
        alerts = []
        if diff:
            alerts.append(
                note(
                    "装箱单与当前单票不符，请先核对差额。|Packing and shipment differ. Reconcile before accepting.",
                    "warning",
                )
            )
        if r.state == "accepted" and not ok:
            alerts.append(
                note(
                    "核收时的运单或货物资料已变，已停止新标签。|Shipment or cargo changed after review. New labels are disabled.",
                    "warning",
                )
            )
        if job.category in REVIEWED or any(
            row["category"] in REVIEWED for row in manifest["lines"]
        ):
            alerts.append(
                note(
                    "核收前请完成并记录专项复核。|Record the required special cargo review before acceptance.",
                    "warning",
                )
            )
        groups = [
            group(
                "货主交单|Packing submission",
                [
                    ("单票|Shipment", external(job, "shipments")),
                    ("客户|Client", job.customer_name),
                    ("联系人|Contact", r.access.contact),
                    ("客户装箱单|Client list", manifest["reference"]),
                    ("运输单元|Equipment", f"{job.quantity} × {job.equipment}"),
                    ("说明|Instructions", manifest["note"]),
                    ("客户回复|Reply", v.answer),
                    ("终止或补正说明|Closure or correction", r.reopening or r.closing_note),
                    ("内部依据|Internal evidence", v.approved.get("evidence", "")),
                    ("专项复核|Special review", v.approved.get("review", "")),
                    ("转入明细|Rows created", len(v.approved.get("created", []))),
                    ("SHA-256", v.checksum),
                ],
            ),
            table(
                "装载汇总|Unit totals",
                [
                    "单元|Unit",
                    "件数|Packages",
                    "毛重 kg|Gross kg",
                    "净重 kg|Net kg",
                    "体积 m³|Volume m³",
                ],
                [
                    [a["unit"], a["packages"], a["weight"], a["net"], a["volume"]]
                    for a in manifest["groups"]
                ],
            ),
            table(
                "核对单票|Check shipment",
                ["字段|Field", "装箱单|List", "单票|Shipment", "差异|Difference"],
                [
                    [title, totals[k], current[k], "!" if k in diff else ""]
                    for k, title in (("packages", "件数"), ("weight", "kg"), ("volume", "m³"))
                ]
                + [[k, manifest["shipment"][k], current[k], "!"] for k in diff if k in p.SCOPE],
            ),
            table(
                "包件明细|Packages",
                [
                    "单元|Unit",
                    "件号|Range",
                    "品名|Goods",
                    "货类|Category",
                    "货号|SKU",
                    "产地|Origin",
                    "包装|Pack",
                    "件数|Pcs",
                    "毛重 kg|Gross kg",
                    "净重 kg|Net kg",
                    "体积 m³|m³",
                    "尺寸 cm|Dimensions cm",
                    "批次|Lot",
                    "序列号|Serial",
                    "唛头|Marks",
                    "温度|Temp",
                ],
                [
                    [
                        a["unit"],
                        f"{a['first']}–{a['last']}",
                        a["goods"],
                        a["category"],
                        a.get("sku"),
                        a["country"],
                        a["package_type"],
                        a["packages"],
                        a["weight"],
                        a.get("net"),
                        a["volume"],
                        " × ".join(a[k] for k in p.DIM if k in a),
                        a.get("lot"),
                        a.get("serial"),
                        a.get("marks"),
                        " / ".join(a[k] for k in ("temp_min", "temp_max") if k in a),
                    ]
                    for a in manifest["lines"]
                ],
            ),
            table(
                "历史版本|Versions",
                [
                    "版|Rev.",
                    "时间|Received",
                    "状态|State",
                    "回复|Reply",
                    "经办|By",
                    "撤回核收|Revoked",
                    "SHA-256",
                ],
                [
                    [
                        e.revision,
                        stamp(e.created_at),
                        state(e.result or "submitted", p.STATES),
                        e.answer,
                        e.reviewer.user.username if e.reviewer_id else "",
                        e.revoked_note,
                        e.checksum,
                    ]
                    for e in r.editions.select_related("reviewer__user").defer("manifest")
                ],
            ),
        ]
        return page(
            *groups,
            notes=alerts,
            extra=dict(
                valid=ok, state=r.state, differences=diff, shipment=job.pk, revision=r.revision
            ),
        )

    def criteria(self, r):
        return [
            count(
                "job_version",
                "单票版本|Shipment version",
                default=r.shipment.version,
                readonly=True,
            ),
            choice(
                "use",
                "核收方式|Action",
                dict(
                    keep="仅核收箱单|Accept packing list only",
                    adopt="转为本票货物明细|Create shipment cargo lines",
                ),
            ),
            area("review", "专项复核依据（如适用）|Special review evidence if applicable", 180),
            proof("内部核对依据|Internal evidence"),
            *RESPOND,
        ]

    @command(
        "review",
        "核收装箱单|Accept list",
        "criteria",
        when=lambda r: r.state == "submitted" and criteria(r),
        style="primary",
        help="核收后货主可下载装箱单并按具备的运单资料生成包件标签。|After acceptance the shipper can download the list and generate eligible labels.",
    )
    def review(self, r, d):
        accept(self.req, r, d)

    @command(
        "return", "要求补正|Request correction", RESPOND, when=lambda r: r.state == "submitted"
    )
    def return_plan(self, r, d):
        v = p.checked(r)
        revise(
            v,
            result="change",
            reviewer=self.req.member,
            processed=timezone.now(),
            answer=d["answer"],
        )
        revise(r, state="change", owner=self.req.member)
        p.follow(self.req, r)

    @command(
        "revoke",
        "撤回核收|Revoke acceptance",
        RESPOND,
        when=lambda r: r.state == "accepted" and criteria(r),
        style="danger",
        help="标签将停止生成。已转入的货物明细保留，须单独复核。|Stops new labels. Reconcile any cargo rows separately.",
    )
    def revoke(self, r, d):
        v = p.checked(r)
        revise(v, revoked_by=self.req.member, revoked_at=timezone.now(), revoked_note=d["answer"])
        revise(r, state="change", owner=self.req.member, reopening=d["answer"])
        p.follow(self.req, r)

    @command(
        "void", "终止交接|Close review", RESPOND, when=lambda r: r.state in p.OPEN, style="danger"
    )
    def void(self, r, d):
        p.end(self.req, r, "void", d["answer"])
