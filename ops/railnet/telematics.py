# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Agreed TD105 subset for exchanging train reports, status bundles and replies."""

import re
from datetime import UTC, datetime
from uuid import uuid4

from django.utils import timezone
from lxml import etree as ET

from ..boards.freight import ensure
from ..cds.schemas import child, nodes, read
from ..rail import timetable as t
from ..rail.equipment import normalized
from . import xsd

PROTOCOL = "tel-4"
WAGONS = "5020"
ACTUAL = "4005"
FORECAST = "4004"
INTERRUPTED = "4006"
RECEIPT = "2007"
ERROR = "9000"
ACK = "LI"
LABELS = {
    ACTUAL: "运行实绩|Running information",
    FORECAST: "运行预计|Forecast",
    INTERRUPTED: "运行中断|Interruption",
    WAGONS: "车皮事件|Wagon status",
    RECEIPT: "收件通知|Receipt confirmation",
    ERROR: "处理差错|Processing error",
    ACK: "技术确认|Technical reply",
}
ROOTS = {
    ACTUAL: "TrainRunningInformationMessage",
    FORECAST: "TrainRunningForecastMessage",
    INTERRUPTED: "TrainRunningInterruptionMessage",
    WAGONS: "WagonStatusMessages",
    RECEIPT: "ReceiptConfirmationMessage",
    ERROR: "ErrorMessage",
}
SOURCES = {
    "in": "仅接收|Inbound only",
    "im": "经核准报告运行信息|Authorised train reporting",
    "ru": "经核准报告车皮动向|Authorised wagon reporting",
    "both": "经核准报告两类信息|Both authorised",
}
TYPES = {
    "01": "终到|Destination",
    "02": "始发|Origin",
    "03": "到站|Arrival",
    "04": "出站|Departure",
    "05": "通过|Pass",
}
STATUS = {"1": "新报|Original", "2": "修订|Correction", "3": "撤销|Cancellation"}
TRAIN_NUMBER = "OperationalTrainNumberIdentifier/OperationalTrainNumber"


def timestamp(value):
    try:
        dt = datetime.fromisoformat(value)
        ensure(timezone.is_aware(dt) and 1900 <= dt.year <= 9998, "请使用带时区的报文时间。")
        return dt.astimezone(UTC)
    except (TypeError, OverflowError, ValueError):
        ensure(False, "请核对报文时间和时区。")


def iso(value):
    return value.astimezone(UTC).isoformat()


def compatible(local, remote, service):
    ensure(
        all(re.fullmatch("[A-Z0-9]{4}", v) for v in (local, remote)) and local != remote,
        "请核对两端不同的四位机构代码。",
    )
    ensure(
        re.fullmatch("[0-9A-Z]{1,8}", service), "本交换约定使用 1 至 8 位大写字母或数字的运行号。"
    )


def profile(train, d):
    ensure(d["edition"] in ("4.0", "4.0.0"), "请使用经核定的 TD105 4.0 系列约定。")
    entries = d.pop("locations")
    different = {v.station_id: v.station for v in t.calls(train)}
    places = {}
    for item in entries:
        s = item["station"]
        ensure(s.pk in different and str(s.pk) not in places, "请逐站登记本班列的站点，避免重复。")
        point = [s.place[:2], item["primary"]]
        ensure(point not in places.values(), "相同国家与主位置码无法区分两个车站。")
        places[str(s.pk)] = point
    ensure(len(places) == len(different), "请提供全部办理站的主位置码。")
    return dict(
        locations=places, **{k: d.pop(k) for k in ("scope", "instance", "remote_name", "edition")}
    )


def match_call(channel, loc, stops):
    key = [read(loc, "CountryCodeISO"), int(read(loc, "LocationPrimaryCode"))]
    candidates = [s for s in stops if channel.profile["locations"][str(s.station_id)] == key]
    ensure(candidates, "报文地点与本班列约定不符。")
    return candidates


def put(obj, name, value=None):
    n = ET.SubElement(obj, "{" + xsd.NS + "}" + name)
    if value is not None:
        n.text = str(value)
    return n


def location(root, name, profile, stop):
    node = put(root, name)
    country, number = profile["locations"][str(stop.station_id)]
    put(node, "CountryCodeISO", country)
    put(node, "LocationPrimaryCode", str(number).zfill(5))


def header(ch, kind, now):
    root = ET.Element("{" + xsd.NS + "}" + ROOTS[kind], nsmap={None: xsd.NS})
    head = put(root, "MessageHeader")
    ref = put(head, "MessageReference")
    put(ref, "MessageType", kind)
    put(ref, "MessageTypeVersion", ch.profile["edition"])
    put(ref, "MessageIdentifier", str(uuid4()))
    put(ref, "MessageDateTime", iso(now))
    put(head, "Sender", ch.local)
    put(head, "Recipient", ch.remote)
    return root


def train_number(root, ch):
    put(put(root, "OperationalTrainNumberIdentifier"), "OperationalTrainNumber", ch.service)


def running_status(event, last):
    if event.kind == "arrive":
        return "01" if event.call.seq == last else "03"
    return "02" if event.call.seq == 1 else "04"


def build(channel, kind, event, now, reference=None):
    root = header(channel, kind, now)
    if kind == RECEIPT:
        ensure(
            reference
            and reference.inbound
            and reference.state in ("checked", "adopted")
            and reference.channel_id == channel.pk
            and reference.message not in (ACK, ERROR, RECEIPT),
            "请引用已核对的伙伴消息。",
        )
        item = put(root, "RelatedReference")
        put(item, "RelatedType", reference.message)
        put(item, "RelatedIdentifier", reference.identifier)
        put(item, "RelatedMessageDateTime", iso(reference.prepared))
    else:
        ensure(
            event and event.train_id == channel.train_id and event.kind in ("arrive", "depart"),
            "只可选择本班实际到发回执。",
        )
        stop = event.call
        scope = channel.profile["scope"]
        if kind == ACTUAL:
            ensure(scope in ("im", "both"), "未登记运行报告许可。")
            put(root, "MessageStatus", "1")
            train_number(root, channel)
            report = put(root, "TrainLocationReport")
            location(report, "Location", channel.profile, stop)
            put(report, "LocationDateTime", iso(event.at))
            put(report, "TrainLocationStatus", running_status(event, channel.train.calls.count()))
            put(
                report,
                "BookedLocationDateTime",
                iso(stop.start if event.kind == "arrive" else stop.end),
            )
        elif kind == WAGONS:
            ensure(scope in ("ru", "both"), "未登记车皮报告许可。")
            vehicles = event.details["vehicles"]
            ensure(1 <= len(vehicles) <= 500, "每份车皮事件需 1 至 500 辆车。")
            for serial in vehicles:
                item = put(root, "WagonStatusMessage")
                put(item, "ReportingRU", channel.local)
                put(item, "MessageCreationDateTime", iso(now))
                put(item, "WagonNumberFreight", serial)
                row = put(item, "Event")
                put(row, "EventType", "04" if event.kind == "arrive" else "03")
                put(row, "EventDateTime", iso(event.at))
                location(
                    put(row, "EventLocationInformation"), "EventLocation", channel.profile, stop
                )
                train_number(put(item, "Train"), channel)
        else:
            ensure(False, "未登记该出站报文类型。")
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True).decode()


def reference(channel, direction, identifier, kind, prepared):
    q = channel.packets.filter(
        inbound=direction, identifier=identifier, message=kind, prepared=prepared
    )
    ref = q.first()
    ensure(ref, "原通报编号、类型或时间不符。")
    return ref


def ack(root, ch):
    info = child(root, "MessageReference")
    ensure(
        read(root, "Sender") == ch.local and read(root, "Recipient") == ch.remote,
        "技术回执应原样引用发件方和接收方。",
    )
    ensure(
        read(root, "RemoteLIName") == ch.profile["remote_name"]
        and int(read(root, "RemoteLIInstanceNumber")) == ch.profile["instance"],
        "技术回执的接口实例与伙伴约定不符。",
    )
    ensure(
        read(root, "MessageTransportMechanism") == "WEBSERVICE",
        "本约定仅接受 Web Service 技术回执。",
    )
    ref = reference(
        ch,
        False,
        read(info, "MessageIdentifier"),
        read(info, "MessageType"),
        timestamp(read(info, "MessageDateTime")),
    )
    ensure(read(info, "MessageTypeVersion") == ref.edition, "技术回执原报文版本不符。")
    return dict(
        message=ACK,
        sender=ch.remote,
        recipient=ch.local,
        identifier=read(root, "AckIndentifier"),
        edition=ref.edition,
        prepared=ref.prepared,
        reference=ref,
        details=dict(
            status=read(root, "ResponseStatus"), reference=ref.identifier, referenced_time=True
        ),
    )


def observe_train(ch, root, kind, prepared, details):
    ensure(read(root, TRAIN_NUMBER) == ch.service, "运行号与班列约定不符。")
    details.update(status=read(root, "MessageStatus"), rows=[])
    stops = t.calls(ch.train)
    interrupted = kind == INTERRUPTED
    for row in nodes(root, "InterruptionPoint" if interrupted else "TrainLocationReport"):
        candidates = match_call(ch, child(row, "Location"), stops)
        planned = read(row, "BookedLocationDateTime", False)
        at = timestamp(
            read(row, "Interruption/InterruptionDateTime" if interrupted else "LocationDateTime")
        )
        if interrupted:
            status = read(root, "TrainRunningInterruptionStatus/TrainInterrupted", False) or "1"
            if planned:
                candidates = [s for s in candidates if timestamp(planned) in (s.start, s.end)]
            if status != "2":
                ensure(at <= prepared, "已发生中断时间晚于发报时间。")
        else:
            status = read(row, "TrainLocationStatus")
            ensure(status in TYPES, "请使用已约定的运行状态。")
            if status == "01":
                candidates = [s for s in candidates if s.seq == len(stops)]
            if status == "02":
                candidates = [s for s in candidates if s.seq == 1]
            if status in ("03", "04", "05"):
                candidates = [s for s in candidates if 1 < s.seq < len(stops)]
            if planned:
                candidates = [
                    s
                    for s in candidates
                    if (s.start if status in ("01", "03") else s.end) == timestamp(planned)
                ]
            if kind == ACTUAL:
                ensure(at <= prepared, "实绩晚于发报时间。")
        ensure(len(candidates) == 1, "无法按原定时间和站码唯一识别站序。")
        stop = candidates[0]
        details["rows"].append(
            dict(seq=stop.seq, call=stop.pk, station=stop.station.code, at=iso(at), status=status)
        )
    ensure(details["rows"], "缺少报告明细。")


def observe_wagons(ch, root, sender, prepared, details):
    stops = t.calls(ch.train)
    cars = {
        s.wagon.serial: s
        for s in t.lineup(ch.train, False)
        if s.wagon.scheme == "evn" and s.state not in ("void", "missed", "replaced")
    }
    observed = set()
    rows = []
    for row in nodes(root, "WagonStatusMessage"):
        serial = read(row, "WagonNumberFreight")
        normalized("evn", "", serial)
        ensure(serial in cars, "本班列未登记报文中的 EVN。")
        slot = cars[serial]
        ensure(read(row, "ReportingRU") == sender, "报告企业与本次直连约定不符。")
        ensure(read(row, "Train/" + TRAIN_NUMBER) == ch.service, "车皮消息的运行号不符。")
        event = child(row, "Event")
        choices = match_call(ch, child(event, "EventLocationInformation/EventLocation"), stops)
        selected = [s for s in choices if slot.first.seq <= s.seq <= slot.last.seq]
        status = read(event, "EventType")
        if status in ("01", "03"):
            selected = [s for s in selected if s.seq < slot.last.seq]
        if status in ("04", "05"):
            selected = [s for s in selected if s.seq > slot.first.seq]
        ensure(len(selected) == 1, "请核对车辆区间、站序与车皮事件类型。")
        at = timestamp(read(event, "EventDateTime"))
        ensure(
            at <= timestamp(read(row, "MessageCreationDateTime")) <= prepared,
            "车皮事件时间与发报时间不符。",
        )
        stop = selected[0]
        key = (serial, status, stop.pk, at)
        ensure(key not in observed, "同一车皮事件重复。")
        observed.add(key)
        rows.append(
            dict(
                seq=stop.seq,
                call=stop.pk,
                station=stop.station.code,
                at=iso(at),
                status=status,
                wagon=serial,
            )
        )
    details.update(rows=rows)


def inspect(channel, raw, inbound, received):
    root = xsd.inspect(raw)
    if root.tag == "LI_TechnicalAck":
        ensure(inbound, "仅接受外部接口返回的技术确认。")
        return ack(root, channel)
    head = child(root, "MessageHeader")
    ref = child(head, "MessageReference")
    kind = read(ref, "MessageType")
    ensure(
        kind in ROOTS and ROOTS[kind] == ET.QName(root).localname,
        "本通道不支持此类报文或报头类型不符。",
    )
    edition = read(ref, "MessageTypeVersion")
    ensure(edition == channel.profile["edition"], "请核对伙伴约定的消息版本。")
    sender = read(head, "Sender")
    recipient = read(head, "Recipient")
    pair = (channel.remote, channel.local) if inbound else (channel.local, channel.remote)
    ensure((sender, recipient) == pair, "请核对收件机构和发件机构。")
    prepared = timestamp(read(ref, "MessageDateTime"))
    ensure(prepared <= received, "发报时间晚于收件。")
    details = {}
    related = None
    if kind in (ACTUAL, FORECAST, INTERRUPTED):
        observe_train(channel, root, kind, prepared, details)
    if kind == WAGONS:
        observe_wagons(channel, root, sender, prepared, details)
    if kind == RECEIPT:
        parent = child(root, "RelatedReference")
        related = reference(
            channel,
            not inbound,
            read(parent, "RelatedIdentifier"),
            read(parent, "RelatedType"),
            timestamp(read(parent, "RelatedMessageDateTime")),
        )
    if kind == ERROR:
        cause = child(root, "ErrorCauseReference/MessageReference")
        related = reference(
            channel,
            False,
            read(cause, "MessageIdentifier"),
            read(cause, "MessageType"),
            timestamp(read(cause, "MessageDateTime")),
        )
        ensure(
            related.edition == read(cause, "MessageTypeVersion")
            and read(root, "MessageStatus") == "1",
            "请核对差错通知的原文版本或状态。",
        )
        details.update(
            errors=[
                dict(
                    code=read(v, "ErrorCode"),
                    severity=read(v, "Severity"),
                    reason=read(v, "FreeTextField"),
                )
                for v in nodes(root, "Error")
            ]
        )
    if related:
        details["reference"] = related.identifier
        ensure(related.prepared <= prepared, "回执早于原消息。")
    return dict(
        sender=sender,
        recipient=recipient,
        identifier=read(ref, "MessageIdentifier"),
        edition=edition,
        message=kind,
        prepared=prepared,
        reference=related,
        details=details,
    )
