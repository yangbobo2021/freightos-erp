# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Explicit field lists are the disclosure boundary, independent of database additions."""

from dataclasses import dataclass
from functools import cached_property

from ..air.models import AirBooking
from ..billing.models import FreightBill
from ..foundation.roles import COMMERCIAL, STAFF, Role
from ..models import (
    CargoLine,
    Charge,
    Consol,
    Container,
    Customer,
    Document,
    Enquiry,
    Leg,
    Payment,
    Quote,
    Remittance,
    Shipment,
    Task,
)
from ..sea.models import Booking

INTERNAL = (*STAFF, Role.VIEWER, Role.AUDITOR)


@dataclass(frozen=True)
class Subject:
    key: str
    model: type
    title: str
    proof: str
    columns: str
    roles: tuple = INTERNAL
    states: str = ""
    family: str = ""
    identity: str = "number"

    @cached_property
    def fields(self):
        names = ["id", "version", "created_at", "updated_at", *self.columns.split()]
        if self.identity not in names:
            names.insert(1, self.identity)
        return {name: self.model._meta.get_field(name) for name in names}

    @property
    def route(self):
        return ("work/" if self.family == "booking" else "") + self.key

    def path(self, row):
        if self.key in ("cargo", "legs"):
            return f"/shipments/{row['shipment']}?tab={self.key}"
        if self.key == "payments":
            return f"/charges/{row['charge']}"
        return f"/{self.route}/{row['id']}"

    @property
    def resource(self):
        return self.model._meta.model_name


_LANE = "mode direction origin destination "
_MEASURE = "category equipment quantity weight volume goods ready_on "
SUBJECTS = {
    s.key: s
    for s in (
        Subject(
            "customers",
            Customer,
            "客户|Customer",
            "客户档案与账期约定|Party file and terms",
            "name local_name country registration contact email phone address terms_days active parent duplicate_of",
        ),
        Subject(
            "inbox",
            Enquiry,
            "委托|Enquiry",
            "来件原文与逐项核对|Original message and field decisions",
            "subject sender customer body fields state edition source_hash source_name reviewed_at reviewed_by",
            states="new reviewed quoted won archived",
        ),
        Subject(
            "quotes",
            Quote,
            "报价|Quote",
            "选价、审批和客户确认|Pricing, review and acceptance",
            _LANE
            + _MEASURE
            + "customer enquiry predecessor carrier basis currency buy sell valid_until state approval_note approved_at approved_by acceptance accepted_at enquiry_edition surcharges notes",
            COMMERCIAL,
            "draft approved rejected won void",
        ),
        Subject(
            "shipments",
            Shipment,
            "单票|Shipment",
            "委托、成交与运输节点|Instructions, sale and milestones",
            _LANE
            + _MEASURE
            + "stage customer customer_name quote consol owner hbl booking reference shipper consignee packages incoterm direct requested_on accepted_due notes",
        ),
        Subject(
            "consols",
            Consol,
            "集运|Consolidation",
            "主单及运输计划|Master document and schedule",
            _LANE + "carrier vessel voyage mbl etd eta cutoff notes",
        ),
        Subject(
            "air-bookings",
            AirBooking,
            "空运订舱|Air booking",
            "舱位申请与航司确认|Request and airline response",
            "file pieces weight volume state request_ref confirmation applied_at answered_at review reason owner",
            states="requested confirmed travelling arrived rejected cancelled",
            family="booking",
        ),
        Subject(
            "ocean-bookings",
            Booking,
            "海运订舱|Ocean booking",
            "订舱申请与船公司回执|Booking and carrier reply",
            "consol customer partner service equipment slots category service_ref state revision carrier_ref response responded_at notes",
            states="draft requested change confirmed rejected cancelling cancelled moving received closed",
            family="booking",
        ),
        Subject(
            "cargo",
            CargoLine,
            "货物|Cargo line",
            "装箱单与核准货物|Packing list and verified goods",
            "shipment origin_document goods category sku hs_code country packages package_type weight net volume lot serial currency value temp_min temp_max marks void_reason",
            identity="id",
        ),
        Subject(
            "containers",
            Container,
            "货柜|Container",
            "装箱和还箱记录|Stuffing and return",
            "shipment seal returned",
            identity="code",
        ),
        Subject(
            "legs",
            Leg,
            "运输段|Transport leg",
            "发运和到达凭据|Dispatch and arrival",
            "shipment sequence mode carrier service reference origin destination depart_at arrive_at departed_at arrived_at dispatch_evidence arrival_evidence void_reason",
            identity="id",
        ),
        Subject(
            "documents",
            Document,
            "单证|Document",
            "文件指纹、识别及核准|Fingerprint, reading and review",
            "shipment filename kind mime checksum method text fields reviewed_by archived_reason",
        ),
        Subject(
            "charges",
            Charge,
            "费用|Charge",
            "估价与记账凭据|Estimate and posting",
            "shipment service_customer direction cost_stage item party currency amount state invoice due_on pass_through void_reason",
            COMMERCIAL,
            "estimated invoiced paid void",
        ),
        Subject(
            "bills",
            FreightBill,
            "账单|Bill",
            "账单版次与审核|Bill edition and approval",
            "direction party currency state edition reference issue_on due_on preparer reviewer submitted_at approved_at reason",
            COMMERCIAL,
            "draft review returned issued held adjusting cancelled void",
        ),
        Subject(
            "remittances",
            Remittance,
            "收付款|Remittance",
            "资金流水与银行凭据|Cash movement and bank reference",
            "party direction currency paid_on amount reference actor",
            COMMERCIAL,
            family="payment",
        ),
        Subject(
            "payments",
            Payment,
            "核销|Allocation",
            "资金分配与冲销记录|Allocation and reversal",
            "charge remittance amount reference paid_on actor reversed_reason",
            COMMERCIAL,
            family="payment",
            identity="id",
        ),
        Subject(
            "tasks",
            Task,
            "任务|Task",
            "责任人、期限与完成说明|Assignment, due date and resolution",
            "shipment title notes owner due_on target_at priority completed_at resolution source",
        ),
    )
}

BY_MODEL = {s.model: s for s in SUBJECTS.values()}
BY_RESOURCE = {s.resource: s for s in SUBJECTS.values()}


def allowed(role):
    return {k: s for k, s in SUBJECTS.items() if role in s.roles}


def permitted_fields(subject, role):
    if role not in subject.roles:
        return {}
    return {
        k: f
        for k, f in subject.fields.items()
        if not f.is_relation
        or f.related_model not in BY_MODEL
        or role in BY_MODEL[f.related_model].roles
    }
