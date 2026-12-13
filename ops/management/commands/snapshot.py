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
from django.core.management.base import BaseCommand, CommandError

CHECK_TABLES = ("ops_workspace", "ops_audit", "ops_document", "ops_charge")
DISCARD = ("django_session", "ops_invitation", "ops_clientinvite")


@contextmanager
def reserve(path):
    """Only remove a file created by this operation if that operation fails."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        try:
            yield f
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


def pg_restore(path, target):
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


def verify(path):
    meta = json.loads(manifest(path).read_text())
    if (
        not isinstance(meta, dict)
        or meta.get("version") != 1
        or meta.get("engine") not in ("sqlite3", "postgresql")
        or meta.get("size") != path.stat().st_size
        or meta.get("sha256") != digest(path)
    ):
        raise CommandError("Snapshot manifest or checksum mismatch")
    check(path, meta["engine"])
    return meta


class Command(BaseCommand):
    help = "Create or verify a private backup, or restore a trusted backup to a NEW destination."
    requires_system_checks = []

    def add_arguments(self, parser):
        modes = parser.add_subparsers(dest="mode", required=True)
        modes.add_parser("backup").add_argument("--output", type=Path)
        modes.add_parser("verify").add_argument("file", type=Path)
        restore = modes.add_parser("restore")
        restore.add_argument("file", type=Path)
        restore.add_argument("--to", required=True)

    def handle(self, *args, **options):
        import psycopg

        try:
            self.run_command(**options)
        except (FileExistsError, psycopg.errors.DuplicateDatabase) as err:
            raise CommandError("Destination already exists. Use a new destination.") from err
        except (sqlite3.Error, OSError, ValueError) as err:
            raise CommandError(f"Unable to process snapshot: {err}") from err
        except psycopg.Error as err:
            raise CommandError(
                "Cannot create or connect to database. Check PostgreSQL settings and privileges."
            ) from err

    def run_command(self, mode, **options):
        config = settings.DATABASES["default"]
        engine = config["ENGINE"].rsplit(".", 1)[1]
        if mode == "backup":
            stamp = datetime.now(UTC)
            suffix = "dump" if engine == "postgresql" else "sqlite3"
            filename = f"portfold-{stamp:%Y%m%dT%H%M%S%fZ}.{suffix}"
            path = (options["output"] or settings.LOCAL_DIR / "backups" / filename).absolute()
            with reserve(path) as output, reserve(manifest(path)) as index:
                if engine == "sqlite3":
                    sqlite_copy(Path(config["NAME"]).resolve(), path)
                else:
                    pg_run(
                        [
                            "pg_dump",
                            "--format=custom",
                            "--no-password",
                            "--no-owner",
                            "--no-acl",
                            "--dbname",
                            config["NAME"],
                        ],
                        output,
                    )
                    output.flush()
                    check(path, engine)
                meta = {
                    "version": 1,
                    "engine": engine,
                    "created": stamp.isoformat(),
                    "size": path.stat().st_size,
                    "sha256": digest(path),
                }
                index.write((json.dumps(meta, indent=2) + "\n").encode())
            self.stdout.write(str(path))
            return
        path = options["file"].resolve()
        meta = verify(path)
        if mode == "verify":
            self.stdout.write(f"Verified {meta['engine']} {meta['size']} bytes {meta['sha256']}")
            return
        if engine != meta["engine"]:
            raise CommandError("Use the same database engine for restoration.")
        target = options["to"]
        if engine == "sqlite3":
            destination = Path(target).absolute()
            with reserve(destination):
                sqlite_copy(path, destination, restoring=True)
        else:
            pg_restore(path, target)
        self.stdout.write(
            f"Restored to {target}. Sessions and invitations cleared. Database settings unchanged."
        )
