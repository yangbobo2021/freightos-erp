# SPDX-FileCopyrightText: 2026 yangbobo2021
"""ES-RIS 2025/1 ERIVOY and carrier ERINOT. Original XML remains immutable."""

from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256

from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_aware
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from . import eri_facts as f
from . import eri_schema as xsd


def digest(raw):
    return sha256(raw.encode()).hexdigest()


def iso(at):
    if isinstance(at, str):
        at = datetime.fromisoformat(at)
    return at.astimezone(UTC).isoformat().replace("+00:00", "Z")


def add(parent, name, value=None, **attrs):
    e = ET.SubElement(parent, name, **attrs)
    if value is not None:
        e.text = str(value)
    return e


def values(parent, **fields):
    for key, val in fields.items():
        if val != "" and val is not None:
            add(parent, key, val)


def mapping(kind):
    return dict(
        Syntax="UNOA",
        SyntaxVersion="2",
        MessageType=kind,
        MessageVersion="D",
        MessageRelease="98B",
        MessageControllingAgency="UN",
        AssociationAssignedCode="ERI14",
    )


def identify(parent, tag, serial, voy=False):
    elm = add(parent, tag)
    add(elm, "VesselId", serial)
    add(elm, "VesselIDType" if voy else "VesselIdType", "ENI")


def dimensions(parent, key, row):
    values(add(parent, key), **{k.title(): row[k] for k in f.DIMS})


def port(parent, tag, site):
    add(add(parent, tag), "Locode", site["locode"])


def transport(r, root, voy):
    facts = r.facts
    d = r.params
    calls = facts["calls"]
    lead = facts["fleet"][0]
    t = add(root, "Transport")
    detail = add(t, "TransportDetails", **({} if voy else {"StageQualifier": "20"}))
    values(detail, VoyageNo=facts["voyage"], TransportMode="8", TransportMeans=d["means"])
    identify(detail, "Vessel", lead["serial"], voy)
    values(detail, VesselName=lead["name"], Nationality=lead["flag"])
    if not voy:
        dimensions(t, "TransportDimensions", d)
    loc = add(t, "TransportLocations")
    if voy:
        for i, x in enumerate(calls):
            key = (
                "PlaceOfDeparture"
                if i == 0
                else ("PortOfDestination" if i == len(calls) - 1 else "RoutePoint")
            )
            p = add(loc, key)
            add(p, "ISRS", x["ris"])
            for name, when in (
                ("ETD", x["end"] if i < len(calls) - 1 else ""),
                ("ETA", x["start"] if i else ""),
                ("ATD", x["departed"]),
                ("ATA", x["arrived"]),
            ):
                if when:
                    add(p, name, iso(when))
        sender = add(add(root, "NameAddress"), "MessageSender")
    else:
        a, b = calls[r.section - 1 : r.section + 1]
        port(loc, "PortOfDeparture", a)
        port(loc, "PortOfDestination", b)
        values(loc, ETD=iso(a["end"]), ETA=iso(b["start"]))
        sender = add(add(root, "MessageSenderAddress"), "NameAddress")
        add(sender, "PartyFunction", "MS")
    values(sender, PartyId=r.sender, PartyName=d["name"])
    fleet = add(root, "Barges")
    for craft, profile in zip(facts["fleet"], d["vessels"], strict=True):
        x = add(fleet, "Barge")
        identify(x, "BargeId", craft["serial"], voy)
        values(
            x,
            BargeType=profile["kind"],
            BargeName=craft["name"],
            EquipmentType="BRY" if craft["propulsion"] else "BRN",
        )
        if not voy:
            dimensions(x, "BargeDimensions", profile)


def consignments(root, r):
    lots = r.facts["lots"]
    slots = {x["box"]: x for x in r.params["boxes"]}
    stat = Counter()
    for x in lots:
        if x["box"]:
            size = int(x["equipment"][:2])
            stat[
                (
                    "RNG40" if size >= 40 else "RNG30" if size >= 30 else "RNG20",
                    "5" if x["pieces"] else "4",
                )
            ] += 1
    if stat:
        totals = add(root, "ContainerMatrixes")
        for (span, state), n in sorted(stat.items()):
            values(add(totals, "ContainerMatrix"), ContRange=span, Number=n, ContStatus=state)
    items = add(root, "Consignments")
    for x in lots:
        line = add(items, "Consignment")
        values(line, SequenceNo=x["seq"], DepartureTime=iso(x["pickup"]["end"]))
        port(line, "PortOfLoading", x["pickup"])
        port(line, "PortOfDischarge", x["drop"])
        add(line, "ArrivalTime", iso(x["drop"]["start"]))
        item = add(add(line, "GoodsItems"), "GoodsItem")
        values(item, GoodsItemNo=1, NumberOfPackages=x["pieces"] or 1)
        add(add(item, "AdditionalInfo"), "TypeOfGood", "N")
        add(add(item, "GoodsDescription"), "GoodsName", x["cargo"])
        group = add(item, "GoodSplitGoodsPlacements")
        place = add(group, "SplitGoodsPlacement")
        identify(place, "Placement", x["vessel"])
        values(place, Weight=x["kg"])
        if x["box"]:
            add(place, "NetWeight", x["contents"])
            slot = slots[x["box"]]
            values(
                add(group, "ContainerStowage"),
                ContainerIdentificationCode=x["box"],
                ContainerType=slot["iso"],
                StowageLocation=slot["slot"],
                Weight=x["contents"],
            )


def compose(r):
    voy = r.message == f.VOY
    d = r.params
    root = ET.Element(
        r.message.upper(),
        nsmap={None: xsd.namespace(r.message)},
        VersionMajor="1",
        VersionMinor="4",
    )
    header = add(root, "MessageId")
    values(
        header,
        SenderId=r.sender,
        ReceiverId=r.receiver,
        GenerationDateTime=iso(r.generated),
        AckRequest="" if voy else "1",
        TestIndicator="1" if r.usage == "test" else "",
        MessageType="404" if voy else "CAR",
        MessageNo=r.number,
        MessageFunction=r.function,
        CommonDenominator=r.common,
    )
    if not voy:
        values(add(root, "EDIMapping"), **mapping("IFTDGN"))
    add(root, "PrivacyStatement", "N" if voy else "false")
    if r.previous_id:
        add(root, "MessageRef", r.previous.number)
    if voy:
        vi = add(root, "VoyageInformation")
        add(vi, "DocumentIssueDate", iso(r.generated))
        status = (
            "CAN"
            if r.function == "1"
            else "NAV"
            if any(x["departed"] for x in r.facts["calls"])
            else "PLA"
        )
        add(add(vi, "RoutingInformation"), "StatusCode", status)
    if r.usage == "test":
        add(root, "TestScenarioRef", d["scenario"])
    if r.function == "1" and not voy:
        values(
            add(root, "CancellationInfo"),
            CancelReason=d["reason_code"],
            CancelText=d["reason_text"],
        )
    transport(r, root, voy)
    if not voy:
        consignments(root, r)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True).decode()


def build(r):
    try:
        raw = compose(r)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError("请核对 ERI 数据与 XML 字符。") from exc
    xsd.validate(r.message, raw)
    return raw


def read(node, path):
    return (node.findtext("/".join("{*}" + k for k in path.split("/"))) or "").strip()


def instant(raw):
    try:
        v = parse_datetime(raw)
        ensure(v and is_aware(v) and 1900 <= v.year <= 9998, "请核实响应生成时间和时区。")
        return v.astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise ValidationError("请核实响应生成时间。") from exc


def receipt(r, d):
    root = xsd.validate(f.RSP, d["response"])
    for key, value in mapping("APERAK").items():
        ensure(read(root, "EDIMapping/" + key) == value, "请核实回执的 EDI 版本与映射。")
    h = root.find("{*}MessageId")
    for key, value in dict(
        SenderId=r.receiver,
        ReceiverId=r.sender,
        MessageType="CAR",
        MessageFunction="9",
        CommonDenominator=r.common,
        TestIndicator="1" if r.usage == "test" else "",
    ).items():
        ensure(read(h, key) == value, "回执与原报文不匹配 · " + key)
    ensure(read(root, "MessageRef") == r.number, "回执未引用本报文。")
    ref = read(h, "MessageNo")
    ensure(ref and ref != r.number, "请核对回执自身编号。")
    gen = instant(read(h, "GenerationDateTime"))
    ensure(r.sent <= gen <= d["at"], "回执时间不在原文交付与实际收到之间。")
    decision = read(root, "MessageDateTime")
    ensure(not decision or r.sent <= instant(decision) <= d["at"], "回执处理时间不符。")
    state = read(h, "ResponseType")
    error = read(root, "ErrorInformation/ErrorCode")
    notes = [
        (x.text or "").strip() for x in root.findall("{*}ErrorInformation/{*}ErrorDescription")
    ]
    ok = state == "AP"
    ensure(
        (ok and not error and not notes) or (not ok and error and notes and all(notes)),
        "通过与拒绝信息不一致，退件须附原因代码与说明。",
    )
    parties = [
        p
        for p in root.findall("{*}NamesAddresses/{*}NameAddress")
        if read(p, "PartyFunction") == "MS"
    ]
    ensure(len(parties) == 1 and read(parties[0], "PartyName"), "请核实回执发送单位。")
    return (
        ref,
        state,
        dict(generated=iso(gen), party=read(parties[0], "PartyName"), error=error, notes=notes),
    )
