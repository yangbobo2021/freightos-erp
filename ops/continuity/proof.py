# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Stream a deterministic in-engine proof of the records retained after restore."""

import hashlib
import json
import re
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from django.core.management.base import CommandError

CHECK_TABLES = ("ops_workspace", "ops_audit", "ops_document", "ops_charge")
DISCARD = ("django_session", "ops_invitation", "ops_clientinvite")
ORIGINALS = {
    "ops_original": "payload",
    "ops_document": "data",
    "ops_enquiry": "original",
    "ops_enquiryreply": "original",
    "ops_attachment": "data",
    "ops_biddocument": "data",
    "ops_paperissue": "data",
    "ops_receiptadvice": "data",
    "ops_supplierpacket": "data",
    "ops_supplierenvelope": "data",
    "ops_airadvice": "source",
    "ops_oceanadvice": "source",
    "ops_openingbatch": "data",
    "ops_carriernotice": "data",
    "ops_cargoedition": "payload",
}


def stable(value):
    if isinstance(value, (memoryview, bytes, bytearray)):
        return ["bytes", len(value), hashlib.sha256(value).hexdigest()]
    if isinstance(value, datetime) and value.tzinfo:
        return value.astimezone(UTC).isoformat()
    if isinstance(value, (datetime, time, date)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal, timedelta)):
        return str(value)
    raise TypeError(f"Unknown persisted type: {type(value).__name__}")


def encode(value):
    return json.dumps(
        value, default=stable, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def tables(db, pg):
    query = (
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        if pg
        else "SELECT name FROM sqlite_schema WHERE type='table'"
    )
    return {row[0] for row in db.execute(query)}


def retained(names, *, legacy=False):
    # All current and historical Portfold tables plus user identities and applied migrations.
    return sorted(
        name
        for name in names
        if (
            re.fullmatch(r"ops_[a-z0-9_]+", name)
            or name in ("auth_user", "django_migrations")
            or not legacy
            and (name == "django_content_type" or re.fullmatch(r"auth_[a-z0-9_]+", name))
        )
        and name not in DISCARD
    )


@contextmanager
def read_rows(db, pg, table):
    # The table names come exclusively from retained(). A server-side cursor keeps the
    # whole set of binary documents out of memory.
    cursor = db.cursor(name="portfold_snapshot") if pg else db.cursor()
    try:
        if pg:
            cursor.itersize = 4 if table in ORIGINALS or table.startswith("ops_enquiry") else 64
        prefix = "public." if pg else ""
        cursor.execute(f'SELECT * FROM {prefix}"{table}" ORDER BY id')
        columns = [col[0] for col in cursor.description]
        yield columns, cursor
    finally:
        cursor.close()


def inventory(db, pg, *, restored=False, legacy=False):
    if pg and not legacy:
        # The application loader expects all raw PG timestamps to be returned in UTC.
        # Direct libpq connections can inherit a different session time zone.
        db.execute("SET LOCAL TIME ZONE 'UTC'")
    names = tables(db, pg)
    if not names.issuperset(CHECK_TABLES):
        raise CommandError("Missing required Portfold tables")
    if restored:
        for table in DISCARD:
            if table in names and db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                raise CommandError("Restored instance still has sessions or invitations")
    result = {
        "format": 1 if legacy else 2,
        "rows": 0,
        "files": 0,
        "bytes": 0,
        "checked": 0,
        "tables": {},
    }
    for table in retained(names, legacy=legacy):
        with read_rows(db, pg, table) as (columns, stream):
            checksum = hashlib.sha256(encode(columns) + b"\n")
            originals = ORIGINALS.get(table)
            mail = originals == "original"
            field = "sha256" if table == "ops_original" else "source_hash" if mail else "checksum"
            verify = originals in columns and field in columns
            portal = columns.index("portal_id") if mail and "portal_id" in columns else None
            count = 0
            for row in stream:
                if verify and (portal is None or row[portal] is None):
                    data = row[columns.index(originals)]
                    if data is not None:
                        if hashlib.sha256(data).hexdigest() != row[columns.index(field)]:
                            raise CommandError(
                                f"Stored file checksum mismatch in {table}. Check the source."
                            )
                        result["checked"] += 1
                for item in row:
                    if isinstance(item, (bytes, bytearray, memoryview)):
                        result["files"] += 1
                        result["bytes"] += len(item)
                checksum.update(encode(row) + b"\n")
                count += 1
        result["tables"][table] = {"rows": count, "sha256": checksum.hexdigest()}
        result["rows"] += count
    result["sha256"] = hashlib.sha256(encode(result)).hexdigest()
    return result


def validate(proof):
    if (
        not isinstance(proof, dict)
        or type(proof.get("format")) is not int
        or proof["format"] not in (1, 2)
    ):
        raise CommandError("Missing business content inventory")
    without_hash = {key: v for key, v in proof.items() if key != "sha256"}
    if hashlib.sha256(encode(without_hash)).hexdigest() != proof.get("sha256"):
        raise CommandError("Invalid business inventory digest")
    if not isinstance(proof.get("tables"), dict) or not set(CHECK_TABLES) <= set(proof["tables"]):
        raise CommandError("Invalid business inventory tables")
    if any(
        type(proof.get(k)) is not int or proof[k] < 0 for k in ("rows", "files", "bytes", "checked")
    ):
        raise CommandError("Invalid business inventory counts")
    for table, value in proof["tables"].items():
        if (
            not retained([table], legacy=proof["format"] == 1)
            or not isinstance(value, dict)
            or type(value.get("rows")) is not int
            or value["rows"] < 0
            or not re.fullmatch("[a-f0-9]{64}", str(value.get("sha256", "")))
        ):
            raise CommandError("Invalid business table inventory")
    if proof["rows"] != sum(v["rows"] for v in proof["tables"].values()):
        raise CommandError("Business inventory totals do not match")


def compare(actual, expected):
    if expected != actual:
        differing = sorted(
            k
            for k in set(expected["tables"]) | set(actual["tables"])
            if expected["tables"].get(k) != actual["tables"].get(k)
        )
        raise CommandError(
            "Business inventory mismatch. Do not use this copy. " + ", ".join(differing[:4])
        )
