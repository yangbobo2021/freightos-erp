# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Backup, verify or restore Portfold to a new file / PostgreSQL database."""

import hashlib
import json
import os
import re
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import CommandError

from .proof import CHECK_TABLES, DISCARD, compare, inventory, validate


@contextmanager
def reserve(path):
    """Only remove a file created by this operation if that operation fails."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # O_EXCL is the authority even when two recovery jobs start simultaneously.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            yield f
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def sqlite_copy(source, destination, *, restoring=False):
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader,
        closing(sqlite3.connect(destination)) as writer,
    ):
        reader.backup(writer)
        if restoring:
            with writer:
                tables = {
                    row[0]
                    for row in writer.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                for table in DISCARD:
                    if table == "ops_clientinvite" and table not in tables:
                        continue
                    writer.execute(f"DELETE FROM {table}")
    check_sqlite(destination)


def check_sqlite(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise CommandError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise CommandError("SQLite foreign key check failed")
        for table in CHECK_TABLES:
            db.execute(f"SELECT id FROM {table} LIMIT 1")


def pg_run(args, output=subprocess.DEVNULL):
    config = settings.DATABASES["default"]
    env = os.environ.copy()
    for option in (
        "host",
        "port",
        "user",
        "password",
        "sslmode",
        "sslcert",
        "sslkey",
        "sslrootcert",
        "service",
        "passfile",
        "options",
    ):
        value = config.get(option.upper()) or config["OPTIONS"].get(option)
        if value:
            env["PG" + option.upper()] = str(value)
    result = subprocess.run(
        args, stdout=output, env=env, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, check=False
    )
    if result.returncode:
        raise CommandError(
            f"{args[0]} failed ({result.returncode}). Check the database, permissions and client version."
        )
    return result.stdout


def pg_restore(path, target, proof):
    import psycopg
    from django.db import connection
    from psycopg import sql

    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", target):
        raise CommandError(
            "Use a new lowercase database name with letters, digits and underscores."
        )
    params = connection.get_connection_params()
    # CREATE DATABASE intentionally fails if a target already exists. Never drop or alter it.
    with psycopg.connect(**params, autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(target)))
    params["dbname"] = target
    try:
        pg_run(
            [
                "pg_restore",
                "--no-password",
                "--exit-on-error",
                "--single-transaction",
                "--no-owner",
                "--no-acl",
                "--dbname",
                target,
                str(path),
            ]
        )
        with psycopg.connect(**params) as db:
            for table in CHECK_TABLES:
                db.execute(sql.SQL("SELECT id FROM {} LIMIT 1").format(sql.Identifier(table)))
            for table in DISCARD:
                if (
                    table == "ops_clientinvite"
                    and not db.execute("SELECT to_regclass(%s)", [table]).fetchone()[0]
                ):
                    continue
                db.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier(table)))
            if proof:
                compare(inventory(db, True, restored=True, legacy=proof["format"] == 1), proof)
    except CommandError as err:
        raise CommandError(f"{err} Do not use the newly created database {target}.") from err
    except Exception as err:
        raise CommandError(
            f"Recovery failed. Do not use the newly created database {target}."
        ) from err


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def check(path, engine):
    if engine == "postgresql":
        toc = pg_run(["pg_restore", "--list", str(path)], subprocess.PIPE)
        if not all(f" TABLE DATA public {name} ".encode() in toc for name in CHECK_TABLES):
            raise CommandError("PostgreSQL archive is missing required public tables")
    else:
        check_sqlite(path)


def manifest(path):
    return path.with_name(path.name + ".json")


def metadata(path):
    """Read the inventory without treating the archive as verified."""
    meta = json.loads(manifest(path).read_text())
    if (
        not isinstance(meta, dict)
        or type(meta.get("version")) is not int
        or meta["version"] not in (1, 2)
        or meta.get("engine") not in ("sqlite3", "postgresql")
        or type(meta.get("size")) is not int
        or meta["size"] <= 0
        or meta["size"] != path.stat().st_size
        or not re.fullmatch("[a-f0-9]{64}", str(meta.get("sha256", "")))
    ):
        raise CommandError("Snapshot manifest or checksum mismatch")
    if (
        not isinstance(meta.get("created"), str)
        or not datetime.fromisoformat(meta["created"]).tzinfo
    ):
        raise CommandError("Missing snapshot timestamp")
    if meta["version"] == 2:
        validate(meta.get("inventory"))
    elif "inventory" in meta:
        raise CommandError("Invalid legacy manifest")
    return meta


def verify(path):
    """Verify archive bytes. Only a full restore can compare PostgreSQL table contents."""
    meta = metadata(path)
    if meta["sha256"] != digest(path):
        raise CommandError("Snapshot manifest or checksum mismatch")
    check(path, meta["engine"])
    if meta["version"] == 2 and meta["engine"] == "sqlite3":
        compare(sqlite_proof(path, legacy=meta["inventory"]["format"] == 1), meta["inventory"])
    return meta


def sqlite_proof(path, *, restored=False, legacy=False):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        return inventory(db, False, restored=restored, legacy=legacy)


def pg_backup(output):
    """The dump and the proof must see the exact same committed rows."""
    import psycopg
    from django.db import connection

    with psycopg.connect(**connection.get_connection_params()) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
        pg_run(
            [
                "pg_dump",
                "--format=custom",
                "--no-password",
                "--no-owner",
                "--no-acl",
                "--snapshot",
                snapshot,
                "--dbname",
                settings.DATABASES["default"]["NAME"],
            ],
            output,
        )
        output.flush()
        return inventory(db, True)


def engine():
    return settings.DATABASES["default"]["ENGINE"].rsplit(".", 1)[1]


def backup(output=None, *, stamp=None, owner=None):
    key = engine()
    stamp = stamp or datetime.now(UTC)
    suffix = "dump" if key == "postgresql" else "sqlite3"
    filename = f"portfold-{stamp:%Y%m%dT%H%M%S%fZ}.{suffix}"
    path = (output or settings.LOCAL_DIR / "backups" / filename).absolute()
    # Publish the manifest last. An incomplete pair is never a usable backup.
    with reserve(manifest(path)) as index:
        with reserve(path) as binary:
            if key == "sqlite3":
                sqlite_copy(Path(settings.DATABASES["default"]["NAME"]).resolve(), path)
                proof = sqlite_proof(path)
            else:
                proof = pg_backup(binary)
                check(path, key)
            meta = {
                "version": 2,
                "engine": key,
                "created": stamp.isoformat(),
                "size": path.stat().st_size,
                "sha256": digest(path),
                "inventory": proof,
            }
            if owner is not None:
                meta["repository"] = owner
            index.write((json.dumps(meta, indent=2) + "\n").encode())
    return path


def restore(path, target):
    path = path.absolute()
    meta = verify(path)
    if engine() != meta["engine"]:
        raise CommandError("Use the same database engine for restoration.")
    proof = meta.get("inventory")
    if meta["engine"] == "sqlite3":
        destination = Path(target).absolute()
        with reserve(destination):
            sqlite_copy(path, destination, restoring=True)
            if proof:
                compare(
                    sqlite_proof(destination, restored=True, legacy=proof["format"] == 1), proof
                )
    else:
        pg_restore(path, target, proof)
    return meta
