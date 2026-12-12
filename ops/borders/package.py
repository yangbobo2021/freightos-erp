# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A portable hand-off for authorized recipients, with no decision notes or database IDs."""

import csv
import io
import json
from hashlib import sha256
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from ..access import Conflict
from ..files import TYPES
from .handoff import verify


def public(data, keys):
    return {k: data[k] for k in keys}


def certificate(cert):
    if cert:
        return public(
            cert,
            (
                "kind",
                "authority",
                "reference",
                "country",
                "scheme",
                "document",
                "sha256",
                "effective",
                "expires",
            ),
        )
    return None


def payload(f):
    e = f.revision.payload
    packet = f.payload
    goods = packet["local"]["goods"]
    invoices = []
    for inv in e["invoices"]:
        rows = []
        for item in inv["items"]:
            row = public(
                item,
                (
                    "position",
                    "sku",
                    "code",
                    "description",
                    "origin",
                    "category",
                    "quantity",
                    "unit",
                    "price",
                    "packages",
                    "package_type",
                    "net",
                    "gross",
                    "procedure",
                    "additional",
                    "method",
                    "preference",
                ),
            )
            rows.append(
                dict(
                    **row,
                    permit=certificate(item["permit"]),
                    origin_proof=certificate(item["origin_proof"]),
                    local=goods.get(str(item["id"]), {}),
                )
            )
        invoices.append(
            dict(
                **public(inv, ("reference", "issued", "currency", "total", "document")), items=rows
            )
        )

    return dict(
        schema="portfold.customs.handoff.v1",
        filing=f.number,
        declaration=e["number"],
        revision=f.revision.revision,
        previous_reference=e["previous_reference"],
        jurisdiction=e["jurisdiction"],
        flow=e["flow"],
        recipient=packet["profile"]["recipient"],
        authority=packet["profile"]["authority"],
        shipment={k: v for k, v in e["shipment"].items() if k != "customer_id"},
        header=e["header"],
        local=packet["local"]["header"],
        definitions=[
            public(x, ("key", "zh", "en", "scope", "kind")) for x in packet["profile"]["fields"]
        ],
        invoices=invoices,
        attachments=packet["attachments"],
    )


def encode(raw):
    return json.dumps(raw, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False).encode(
        "utf-8"
    )


def safe(v):
    if isinstance(v, str) and v.lstrip().startswith(("=", "-", "+", "@", "＝", "－", "＋", "＠")):
        return "'" + v
    return v


def for_review(packet):
    output = io.StringIO(newline="")
    sheet = csv.writer(output, quoting=csv.QUOTE_ALL)
    fields = (
        "position",
        "sku",
        "code",
        "description",
        "origin",
        "quantity",
        "unit",
        "price",
        "packages",
        "package_type",
        "net",
        "gross",
        "procedure",
        "additional",
        "method",
        "preference",
    )
    regional = [x["key"] for x in packet["definitions"] if x["scope"] == "item"]
    sheet.writerow(["invoice", "currency", *fields, *["local." + k for k in regional]])
    for inv in packet["invoices"]:
        for row in inv["items"]:
            sheet.writerow(
                safe(v)
                for v in (
                    inv["reference"],
                    inv["currency"],
                    *[row[k] for k in fields],
                    *[row["local"][k] for k in regional],
                )
            )
    return output.getvalue().encode("utf-8-sig")


def archive(f):
    verify(f)
    contents = payload(f)
    index = []
    out = SpooledTemporaryFile(max_size=4 * 1024 * 1024, mode="w+b")
    try:
        with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:

            def add(path, data):
                z.writestr(path, data)
                index.append(dict(path=path, bytes=len(data), sha256=sha256(data).hexdigest()))

            add("declaration.json", encode(contents))
            add("items.csv", for_review(contents))
            for n, row in enumerate(contents["attachments"], 1):
                doc = f.entry.shipment.documents.get(number=row["number"])
                if doc.version != row["version"] or sha256(doc.data).hexdigest() != row["checksum"]:
                    raise Conflict("原件已更新，请重新核对。")
                ext = next((k for k, v in TYPES.items() if v == doc.mime), ".bin")
                add(f"originals/{n:03d}-{doc.number}{ext}", bytes(doc.data))
            z.writestr(
                "manifest.json",
                encode(
                    dict(
                        filing=f.number,
                        recipient=contents["recipient"],
                        purpose="For the designated recipient to review and file. No submission or clearance implied.",
                        files=index,
                    )
                ),
            )
        out.seek(0)
        return out, "application/zip"
    except Exception:
        out.close()
        raise
