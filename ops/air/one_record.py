# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Small JSON-LD exchange profile for references to an *existing* declaration.

IATA ONE Record, 2026-07 release, ontology 3.3. We exchange a single
consignment and no document bytes. Input has no context expansion, no
datasets, no remote styling, no loading identifiers or following links.
"""

import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import UUID

from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_aware
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure

CARGO = "https://onerecord.iata.org/ns/cargo#"
STATUS = "https://onerecord.iata.org/ns/code-lists/SecurityStatus#"
CODES = {"NSC", "SCO", "SHR", "SPX"}
FIELDS = ("waybill_id", "shipment_id", "declaration_id", "issuer_id", "master_id")
PROFILE = "IATA ONE Record 3.3 · Portfold air declaration links 1"


def identifier(value):
    if not isinstance(value, str) or len(value) > 600:
        return False
    if value.startswith("urn:uuid:"):
        try:
            return value == "urn:uuid:" + str(UUID(value[9:]))
        except ValueError:
            return False
    if not re.fullmatch(r"https://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+", value) or re.search(
        r"%(?![0-9a-fA-F]{2})", value
    ):
        return False
    try:
        parsed = urlsplit(value)
        return bool(
            parsed.hostname
            and not parsed.username
            and not parsed.password
            and "@" not in parsed.netloc
            and (parsed.port or parsed.port is None)
        )
    except ValueError:
        return False


def link(uri):
    return {"@id": uri}


def node(uri, kind, **values):
    return {**link(uri), "@type": CARGO + kind, **{CARGO + k: v for k, v in values.items()}}


def time(raw):
    try:
        dt = raw if isinstance(raw, datetime) else parse_datetime(raw)
        if dt and is_aware(dt) and 1900 <= dt.year <= 9998:
            return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError, TypeError):
        pass
    raise ValidationError("请核实声明出具时间和时区。")


def details(values, direct):
    keys = FIELDS[:-1] if direct else FIELDS
    result = {field: values.get(field) for field in keys}
    ensure(
        all(identifier(v) for v in result.values()) and len(set(result.values())) == len(keys),
        "请填写不同且完整的 HTTPS 或 UUID 对象标识。",
    )
    ensure(not direct or not values.get("master_id"), "直单不能另附合并主单对象。")
    ensure(
        isinstance(values.get("status"), str) and values["status"] in CODES,
        "请按已签发原件核实状态代码。",
    )
    return {**result, "issued_on": time(values.get("issued_on")), "status": values["status"]}


def waybill(master, kind, uri, **data):
    prefix, number = master.split("-")
    return node(
        uri,
        "Waybill",
        waybillPrefix=prefix,
        waybillNumber=number,
        waybillType=link(CARGO + kind),
        **data,
    )


def graph(master, house, values):
    """Use the master identifier only for direct consignments and the master node."""
    item = details(values, not house)
    bill = item["waybill_id"]
    shipment = item["shipment_id"]
    proof = item["declaration_id"]
    result = []
    if house:
        ensure(
            re.fullmatch(r"[A-Z0-9]+", house), "请核实分单号，当前电子格式只允许大写字母和数字。"
        )
        parent = item["master_id"]
        result.append(waybill(master, "MASTER", parent, houseWaybills=link(bill)))
        result.append(
            node(
                bill,
                "Waybill",
                waybillType=link(CARGO + "HOUSE"),
                waybillNumber=house,
                masterWaybill=link(parent),
                shipment=link(shipment),
            )
        )
    else:
        result.append(waybill(master, "DIRECT", bill, shipment=link(shipment)))
    result.append(node(shipment, "Shipment", waybill=link(bill), securityDeclarations=link(proof)))
    result.append(
        node(
            proof,
            "SecurityDeclaration",
            issuedForShipment=link(shipment),
            regulatedEntityIssuer=link(item["issuer_id"]),
            securityStatus=link(STATUS + item["status"]),
            issuedOn={
                "@value": item["issued_on"],
                "@type": "http://www.w3.org/2001/XMLSchema#dateTime",
            },
        )
    )
    return {"@graph": result}


def encoded(raw):
    return (json.dumps(raw, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def checksum(raw):
    return sha256(encoded(raw)).hexdigest()


def distinct(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def reject_constant(_):
    raise ValueError


def extract(text, master, house):
    """Read our bounded exchange representation only, never dereference JSON-LD."""
    if not text.lstrip("\ufeff \n\t\r").startswith(("{", "[")):
        return None
    try:
        packet = json.loads(
            text.lstrip("\ufeff"), object_pairs_hook=distinct, parse_constant=reject_constant
        )
        rows = packet["@graph"]
        if (
            set(packet) != {"@graph"}
            or not isinstance(rows, list)
            or len(rows) != (4 if house else 3)
        ):
            raise ValueError
        by_id = {r["@id"]: r for r in rows}
        (shipment,) = [r for r in rows if r["@type"] == CARGO + "Shipment"]
        (proof,) = [r for r in rows if r["@type"] == CARGO + "SecurityDeclaration"]
        bill = by_id[shipment[CARGO + "waybill"]["@id"]]
        item = {
            "waybill_id": bill["@id"],
            "shipment_id": shipment["@id"],
            "declaration_id": proof["@id"],
            "issuer_id": proof[CARGO + "regulatedEntityIssuer"]["@id"],
            "status": proof[CARGO + "securityStatus"]["@id"].removeprefix(STATUS),
            "issued_on": proof[CARGO + "issuedOn"]["@value"],
        }
        if house:
            item["master_id"] = bill[CARGO + "masterWaybill"]["@id"]
        expected = graph(master, house, item)
        # Preserve equivalent zone offsets and any node order on import.
        expected["@graph"][-1][CARGO + "issuedOn"]["@value"] = item["issued_on"]
        if {r["@id"]: r for r in expected["@graph"]} != by_id:
            raise ValueError
        return details(item, not house)
    except (
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        RecursionError,
        ValidationError,
    ) as exc:
        raise ValidationError(
            "无法核对原件中的电子声明，请使用支持的单票 JSON-LD 格式并检查运单及引用。"
        ) from exc
