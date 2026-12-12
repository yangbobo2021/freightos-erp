# SPDX-FileCopyrightText: 2026 yangbobo2021
"""NCTS Phase 6 XML generation and checks that require the business context."""

from decimal import Decimal
from zoneinfo import ZoneInfo

from django.utils import timezone
from lxml import etree as ET

from ..boards.freight import ensure
from ..transit.preparation import check
from . import schema

HANDLED = {
    "CC028C": "accept",
    "CC029C": "authorize",
    "CC043C": "unload",
    "CC025C": "release",
    "CC045C": "discharge",
    "CC051C": "deny",
    "CC928C": "ack",
    "CC019C": "hold",
    "CC022C": "hold",
    "CC035C": "hold",
    "CC055C": "hold",
    "CC056C": "hold",
    "CC057C": "hold",
    "CC060C": "hold",
    "CC182C": "incident",
    "CC009C": "hold",
}
RELEASE = {
    "1": "全部放行|Full release",
    "2": "部分放行|Partial release",
    "3": "部分放行且监管结束|Partial release, movement closed",
    "4": "不放行|No release",
}
ARRIVAL = "CC007C"
UNLOADING = "CC044C"
OUT = {ARRIVAL: "arrive", UNLOADING: "tally"}
DATE_FIELDS = {
    "CC028C": "declarationAcceptanceDate",
    "CC029C": "releaseDate",
    "CC025C": "releaseDate",
    "CC045C": "writeOffDate",
}
BY_DEST = {"CC007C", "CC044C", "CC025C", "CC043C", "CC057C"}


def read(node, key):
    return (node.findtext(key) or "").strip()


def assess(c, raw, at, incoming=True):
    root = schema.inspect(raw)
    r = c.movement

    def field(key):
        return read(root, key)

    kind = field("messageType")
    ensure(kind in (HANDLED if incoming else OUT), "暂不支持该消息或方向。")
    office = field("CustomsOfficeOfDeparture/referenceNumber")
    destination = field("CustomsOfficeOfDestinationActual/referenceNumber")
    trader = field("TraderAtDestination/identificationNumber")
    holder = field("HolderOfTheTransitProcedure/identificationNumber")
    declared = field("CustomsOfficeOfDestinationDeclared/referenceNumber")
    sender, recipient = field("messageSender"), field("messageRecipient")
    ensure(
        (sender, recipient) == ((c.remote, c.local) if incoming else (c.local, c.remote)),
        "请核实通信方和收发方向。",
    )
    mrn, lrn = field("TransitOperation/MRN"), field("TransitOperation/LRN")
    corr = field("correlationIdentifier")
    if lrn:
        ensure(lrn == r.reference, "LRN 不符。")
    if kind == "CC028C":
        ensure(lrn and mrn and (not r.mrn or mrn == r.mrn), "请核实本地号和转关登记号。")
    elif mrn:
        ensure(r.mrn == mrn, "请先核对本票登记号 MRN。")
    elif not lrn:
        ensure(
            corr and r.events.filter(kind="file", identifier=corr).exists(),
            "请核实消息与递交的关联标识。",
        )
    if kind in BY_DEST:
        ensure(
            destination == (r.arrival_office or r.destination_office) and trader == c.trader,
            "实际目的关区或目的地交易方不符。",
        )
    else:
        ensure(office == r.departure_office, "启运关区不符。")
    if holder:
        ensure(holder == r.guarantee.holder_code, "转关持有人不符。")
    if declared:
        ensure(declared == r.destination_office, "申报目的关区不符。")
    if procedure := field("TransitOperation/declarationType"):
        ensure(procedure == r.procedure, "申报类型与转关程序不符。")
    if kind in DATE_FIELDS:
        text = field("TransitOperation/" + DATE_FIELDS[kind])
        ensure(
            text == at.astimezone(ZoneInfo(c.zone)).date().isoformat(),
            "实际事件日期与报文不符，请核对时区。",
        )
    disposition = field("TransitOperation/releaseIndicator")
    action = (HANDLED if incoming else OUT)[kind]
    if kind == "CC025C":
        ensure(disposition in RELEASE, "请核对 CL164 放行指示。")
        if disposition != "1" or root.find("Consignment") is not None:
            action = "hold"
    if kind == "CC029C":
        exposure = root.findall("Guarantee/GuaranteeReference")
        ensure(
            len(exposure) == 1 and read(exposure[0], "GRN") == r.guarantee.reference,
            "请核对单一担保参考号和实际授权。",
        )
        ensure(
            read(exposure[0], "currency") == r.guarantee.currency
            and Decimal(read(exposure[0], "amountToBeCovered")) == r.balance,
            "担保占用额与回执不符。",
        )
        weight = sum(Decimal(x["weight"]) for x in r.snapshot["loads"])
        ensure(Decimal(field("Consignment/grossMass")) == weight, "回执毛重与申报不符。")
    errors = [
        {k: read(x, k) for k in ("errorPointer", "errorCode", "errorReason")}
        for x in root.findall("FunctionalError")
    ]
    summary = {
        k: field("TransitOperation/" + k)
        for k in (
            "businessRejectionType",
            "rejectionCode",
            "rejectionReason",
            "noReleaseMotivationText",
            "discrepanciesNotificationText",
        )
        if field("TransitOperation/" + k)
    }
    return dict(
        sender=sender,
        recipient=recipient,
        identifier=field("messageIdentification"),
        prepared=field("preparationDateAndTime"),
        message_type=kind,
        details=dict(
            action=action,
            mrn=mrn,
            lrn=lrn,
            correlation=corr,
            office=office or destination,
            holder=holder,
            trader=trader,
            release=disposition,
            errors=errors,
            summary=summary,
        ),
    )


def branch(root, key, value=None):
    child = ET.SubElement(root, key)
    if value is not None:
        try:
            child.text = value
        except (ValueError, TypeError):
            ensure(False, "报文含无效字符。")
    return child


def local(c, t):
    return t.astimezone(ZoneInfo(c.zone)).strftime("%Y-%m-%dT%H:%M:%S")


def build(c, kind, d):
    r = c.movement
    check(r)
    ensure(not r.blocked and r.mrn, "请先核实登记号及未决异常。")
    arrival = kind == ARRIVAL
    office = r.arrival_office or r.destination_office
    if arrival:
        ensure(
            r.state == "moving" and r.departed_at <= d["at"] <= timezone.now(),
            "仅可在实际抵达后准备到达通知。",
        )
        ensure(
            r.arrival_office or r.events.filter(kind="cross").count() == len(r.stops),
            "途中关区未核齐。",
        )
        at = d["at"]
    else:
        ensure(kind == UNLOADING and r.state == "tallied", "请先完成核卸。")
        event = r.events.get(kind="tally")
        ensure(
            not event.detail["discrepancy"],
            "存在差异的卸货申报须通过授权系统核对全部受影响的货项。",
        )
        at = event.at
    root = ET.Element(f"{{{schema.NS}}}" + kind, nsmap={"ncts": schema.NS}, PhaseID="NCTS6")
    for key, value in (
        ("messageSender", c.local),
        ("messageRecipient", c.remote),
        ("preparationDateAndTime", local(c, timezone.now())),
        ("messageIdentification", d["identifier"]),
        ("messageType", kind),
    ):
        branch(root, key, value)
    op = branch(root, "TransitOperation")
    branch(op, "MRN", r.mrn)
    if arrival:
        branch(op, "arrivalNotificationDateAndTime", local(c, at))
        branch(op, "simplifiedProcedure", "1" if d["simplified"] else "0")
        if d["simplified"]:
            ensure(c.authorization and d["auth_type"], "简化程序须核实授权及类别。")
            auth = branch(root, "Authorisation")
            branch(auth, "sequenceNumber", "1")
            branch(auth, "type", d["auth_type"])
            branch(auth, "referenceNumber", c.authorization)
    branch(branch(root, "CustomsOfficeOfDestinationActual"), "referenceNumber", office)
    branch(branch(root, "TraderAtDestination"), "identificationNumber", c.trader)
    if arrival:
        where = branch(branch(root, "Consignment"), "LocationOfGoods")
        branch(where, "typeOfLocation", d["location_kind"])
        branch(where, "qualifierOfIdentification", d["qualifier"])
        if d["qualifier"] == "U":
            diversion = r.events.filter(kind="divert").last()
            branch(
                where, "UNLocode", diversion.detail["destination"] if diversion else r.destination
            )
        elif d["qualifier"] == "V":
            branch(branch(where, "CustomsOffice"), "referenceNumber", office)
        else:
            ensure(d["location_auth"], "请补充地点许可号。")
            branch(where, "authorisationNumber", d["location_auth"])
            if d["additional"]:
                branch(where, "additionalIdentifier", d["additional"])
    else:
        section = branch(root, "UnloadingRemark")
        branch(section, "conform", "1")
        branch(section, "unloadingCompletion", "1")
        branch(section, "unloadingDate", local(c, at)[:10])
        if r.seals:
            branch(section, "stateOfSeals", "1")
        if d["note"]:
            branch(section, "unloadingRemark", d["note"])
    raw = ET.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True).decode()
    return raw, at
