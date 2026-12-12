# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Object observation profile for a verified SSCC at an assigned GLN extension."""

from zoneinfo import ZoneInfo

from ..boards.freight import ensure
from .identifiers import identifier

SCHEMA = "https://ref.gs1.org/standards/epcis/2.0.1/epcis-json-schema.json"
SHA256 = "0f46ff694efffd8d8ce840a33dfde84228add11b516b8b258f3200740ae210af"
CONTEXT = "https://ref.gs1.org/standards/epcis/2.0.1/epcis-context.jsonld"


def document(job):
    meta = job.verification
    ensure(
        job.state == "done" and "event_id" in meta and job.plate.startswith("(00)"),
        "缺少已核验的位置和物流单元。",
    )
    sscc = identifier(job.plate[4:], 18, "SSCC")
    site = "https://id.gs1.org/414/" + identifier(meta["gln"], 13, "GLN")
    at = job.event.at.astimezone(ZoneInfo(job.channel.warehouse.zone))
    event = {
        "type": "ObjectEvent",
        "eventTime": at.isoformat(),
        "eventTimeZoneOffset": at.isoformat()[-6:],
        "eventID": meta["event_id"],
        "epcList": ["https://id.gs1.org/00/" + sscc],
        "action": "OBSERVE",
        "bizStep": "storing",
        "readPoint": {"id": site + "/254/" + meta["extension"]},
        "bizLocation": {"id": site},
    }
    return {
        "@context": [CONTEXT],
        "type": "EPCISDocument",
        "schemaVersion": "2.0",
        "creationDate": job.event.created_at.isoformat(),
        "epcisBody": {"eventList": [event]},
    }
