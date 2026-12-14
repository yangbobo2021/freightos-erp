# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Read a verified, offline local backup by column name. Reject lossy coercions."""

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime
from decimal import Context, Decimal, DecimalException
from pathlib import Path
from uuid import UUID

from django.apps import apps
from django.conf import settings
from django.core.management.base import CommandError
from django.db import models
from django.db.migrations.loader import MigrationLoader

from . import archive, proof
from .library import fingerprint, require


def schema():
    result = {}
    for model in apps.get_models(include_auto_created=True):
        info = model._meta
        fields = sorted(info.local_concrete_fields, key=lambda f: f.column)
        for name in (info.db_table, *(f.column for f in fields)):
            require(re.fullmatch("[a-z][a-z0-9_]*", name), "Review the database column inventory.")
        result[info.db_table] = fields
    return dict(sorted(result.items()))


def check_structure(db, tables):
    expected = set(tables) | {"django_migrations", "sqlite_sequence"}
    names = {name for name in proof.tables(db, False) if not name.startswith("sqlite_stat")}
    require(names == expected, "Table inventory differs. Use a matching release.")
    migrations = set(db.execute("SELECT app,name FROM django_migrations"))
    require(
        set(MigrationLoader(None).disk_migrations) == migrations,
        "Apply all migrations on the source and match both code versions.",
    )
    for table, fields in tables.items():
        columns = {r[1] for r in db.execute(f'PRAGMA table_xinfo("{table}")')}
        require(columns == {f.column for f in fields}, f"Source columns differ in {table}.")
    last = db.execute(
        "SELECT state,basis FROM ops_instanceevent ORDER BY id DESC LIMIT 1"
    ).fetchone()
    require(
        last and last[0] == "paused", "Pause the source and take a new backup before relocation."
    )
    require(
        not json.loads(last[1]).get("sandbox"),
        "Keep isolated trials separate. Do not transfer a sandbox.",
    )
    require(db.execute("SELECT 1 FROM ops_workspace LIMIT 1").fetchone(), "No offices to transfer.")


@contextmanager
def frozen(path, expected):
    require(re.fullmatch("[a-f0-9]{64}", expected), "Supply an independent SHA-256.")
    require(not path.is_symlink() and path.is_file(), "Use an ordinary SQLite snapshot.")
    meta = archive.metadata(path)
    require(
        meta["version"] == 2 and meta["engine"] == "sqlite3" and meta["sha256"] == expected,
        "Use a matching local backup with a business inventory.",
    )
    with tempfile.TemporaryDirectory(prefix="relocate-", dir=settings.LOCAL_DIR) as work:
        copy = Path(work) / "source.sqlite3"
        with path.open("rb") as raw, copy.open("xb") as dest:
            shutil.copyfileobj(raw, dest)
        require(archive.digest(copy) == expected, "Local snapshot checksum mismatch.")
        archive.check_sqlite(copy)
        with closing(sqlite3.connect(copy.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            proof.compare(
                proof.inventory(db, False, legacy=meta["inventory"]["format"] == 1),
                meta["inventory"],
            )
            tables = schema()
            check_structure(db, tables)
            yield db, tables, meta


def unique_pairs(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def exact_float(raw):
    value = float(raw)
    if Decimal(str(value)) != Decimal(raw):
        raise ValueError
    return value


def check_json(value):
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError
        value.encode("utf-8")
    if isinstance(value, dict):
        for key, item in value.items():
            check_json(key)
            check_json(item)
    elif isinstance(value, list):
        for item in value:
            check_json(item)


def decimal_amount(raw, field):
    if type(raw) not in (int, float):
        raise ValueError
    exact = Decimal(str(raw))
    unit = Decimal(1).scaleb(-field.decimal_places)
    # SQLite stores financial fields with numeric affinity. Compare the stored
    # value with Django's actual 15-digit reading and the destination's scale.
    viewed = Context(prec=15).create_decimal_from_float(raw).quantize(unit, context=field.context)
    if not exact.is_finite() or exact != viewed or len(viewed.as_tuple().digits) > field.max_digits:
        raise ValueError
    return viewed


def convert(raw, field):
    if raw is None:
        if not field.null:
            raise ValueError
        return None
    if field.is_relation:
        field = field.target_field
    if isinstance(field, models.BooleanField):
        if type(raw) is not int or raw not in (0, 1):
            raise ValueError
        return bool(raw)
    if isinstance(field, models.DecimalField):
        return decimal_amount(raw, field)
    if isinstance(field, models.IntegerField):
        width = (
            64
            if isinstance(field, models.BigIntegerField)
            else 16
            if isinstance(field, models.SmallIntegerField)
            else 32
        )
        limit = 1 << (width - 1)
        if type(raw) is not int or not -limit <= raw < limit:
            raise ValueError
        return raw
    if isinstance(field, models.DateTimeField):
        if not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?", raw
        ):
            raise ValueError
        stamp = datetime.fromisoformat(raw)
        return stamp.astimezone(UTC) if stamp.tzinfo else stamp.replace(tzinfo=UTC)
    if isinstance(field, models.DateField):
        return date.fromisoformat(raw)
    if isinstance(field, models.UUIDField):
        return UUID(raw)
    if isinstance(field, models.BinaryField) and isinstance(raw, bytes):
        return raw
    if isinstance(field, models.JSONField):
        data = json.loads(raw, object_pairs_hook=unique_pairs, parse_float=exact_float)
        json.dumps(data, allow_nan=False)
        check_json(data)
        return data
    if isinstance(field, (models.CharField, models.TextField)) and isinstance(raw, str):
        if "\x00" in raw or field.max_length and len(raw) > field.max_length:
            raise ValueError
        return raw
    raise ValueError


def records(db, table, fields):
    columns = ", ".join(f'"{f.column}"' for f in fields)
    identifier = next(i for i, f in enumerate(fields) if f.primary_key)
    for row in db.execute(f'SELECT {columns} FROM "{table}" ORDER BY id'):
        normalized = []
        for raw, field in zip(row, fields, strict=True):
            try:
                normalized.append(convert(raw, field))
            except (
                ValueError,
                TypeError,
                OverflowError,
                DecimalException,
                RecursionError,
                AttributeError,
            ) as error:
                raise CommandError(
                    f"Cannot preserve {table} #{row[identifier]} column {field.column}. Check format, length or numeric precision."
                ) from error
        yield normalized


class Inventory:
    """Produce the same canonical record proof before and after copying to PostgreSQL."""

    def __init__(self):
        self.content = {}
        self.offices = {}
        self.money = defaultdict(Decimal)
        self.by_office = defaultdict(Counter)
        self.files = 0
        self.size = 0

    def add(self, table, fields, rows):
        keys = [f.column for f in fields]
        binary = [i for i, f in enumerate(fields) if isinstance(f, models.BinaryField)]
        digest = hashlib.sha256(proof.encode(keys) + b"\n")
        count = 0
        high = 0
        for row in rows:
            values = dict(zip(keys, row, strict=True))
            high = max(high, values["id"])
            count += 1
            digest.update(proof.encode(row) + b"\n")
            office = values.get("workspace_id")
            if table == "ops_workspace":
                self.offices[values["id"]] = {
                    k: values[k]
                    for k in ("id", "name", "training", "time_zone", "base_currency", "sequence")
                }
            if table in (
                "ops_shipment",
                "ops_charge",
                "ops_payment",
                "ops_freightbill",
                "ops_brief",
                "ops_audit",
                "ops_membership",
            ):
                self.by_office[office][table[4:]] += 1
            if table == "ops_charge":
                self.money[office, values["direction"], values["currency"], values["state"]] += (
                    values["amount"]
                )
            for index in binary:
                if row[index] is not None:
                    self.files += 1
                    self.size += len(row[index])
                    if office is not None:
                        self.by_office[office]["originals"] += 1
        self.content[table] = {"sha256": digest.hexdigest(), "rows": count, "max_id": high}

    def describe(self):
        offices = []
        for pk, ws in sorted(self.offices.items()):
            charges = [
                dict(
                    direction=direction, currency=currency, state=state, amount=format(amount, "f")
                )
                for (office, direction, currency, state), amount in sorted(self.money.items())
                if office == pk
            ]
            offices.append(dict(**ws, counts=dict(self.by_office[pk]), charge_lines=charges))
        return dict(
            tables=len(self.content),
            rows=sum(t["rows"] for t in self.content.values()),
            files=self.files,
            bytes=self.size,
            content_sha256=fingerprint(self.content),
            workspaces=offices,
        )


def inspect(db, tables):
    data = Inventory()
    for table, fields in tables.items():
        if table not in proof.DISCARD:
            data.add(table, fields, records(db, table, fields))
    return data
