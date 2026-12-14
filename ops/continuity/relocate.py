# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build a new PostgreSQL deployment from an approved local snapshot."""

import re
import secrets
from contextlib import contextmanager
from copy import deepcopy

import psycopg
from django.core.management.base import CommandError
from django.db import connection, connections, models
from django.db.migrations.executor import MigrationExecutor
from psycopg import sql
from psycopg.types.json import Jsonb

from . import conversion, proof
from .library import fingerprint, require


def destination_fingerprint(admin):
    # Some managed services limit control-file information to a monitoring role.
    row = admin.execute("""
       SELECT current_database(), current_user, oid,
         CASE WHEN has_function_privilege('pg_catalog.pg_control_system()', 'EXECUTE')
              THEN (SELECT system_identifier FROM pg_catalog.pg_control_system()) END
       FROM pg_catalog.pg_database WHERE datname=current_database()
    """).fetchone()
    require(row, "Cannot identify the PostgreSQL connection.")
    return fingerprint(["postgresql", admin.info.host, admin.info.port, *row])


def prevent_unscoped_migrations(*args):
    raise CommandError("A migration attempted to use the maintenance database.")


def database_id(admin, name):
    row = admin.execute("SELECT oid FROM pg_database WHERE datname=%s", (name,)).fetchone()
    return row[0] if row else None


@contextmanager
def staging(admin, target):
    """Only rename after all checks and connections have completed."""
    temp = "portfold_stage_" + secrets.token_hex(12)
    label = sql.Identifier(temp)
    admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(label))
    oid = database_id(admin, temp)
    try:
        yield temp
        require(oid and database_id(admin, temp) == oid, "Staging identity changed.")
        admin.execute(
            sql.SQL("ALTER DATABASE {} RENAME TO {}").format(label, sql.Identifier(target))
        )
    except BaseException:
        # Never drop or replace the source, the requested name or any previously
        # existing database. Only our new, unpublished scratch database qualifies.
        if oid and database_id(admin, temp) == oid:
            try:
                admin.execute(sql.SQL("DROP DATABASE {}").format(label))
            except psycopg.Error as err:
                raise CommandError(
                    f"Copy failed. Isolate the unpublished scratch database {temp}."
                ) from err
        raise


def initialize(temp):
    # The executor installs schema and migration history only. The local backup
    # supplies content types, groups and permissions under their existing IDs.
    alias = "build_" + secrets.token_hex(8)
    config = deepcopy(connection.settings_dict)
    config.update(NAME=temp, CONN_MAX_AGE=0)
    connections.databases[alias] = config
    dest = connections[alias]
    try:
        with dest.cursor() as cur:
            cur.execute("SELECT current_database()")
            require(cur.fetchone()[0] == temp, "Wrong staging database.")
        executor = MigrationExecutor(dest)
        targets = executor.loader.graph.leaf_nodes()
        executor.migrate(targets)
        require(not MigrationExecutor(dest).migration_plan(targets), "Migrations did not complete.")
    finally:
        dest.close()
        del connections[alias]
        del connections.databases[alias]


def columns(fields):
    return sql.SQL(",").join(sql.Identifier(f.column) for f in fields)


def write_table(dest, source, table, fields):
    quoted = sql.Identifier(table)
    require(
        not dest.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(quoted)).fetchone(),
        f"Expected an empty staging table: {table}.",
    )
    query = sql.SQL("COPY {} ({}) FROM STDIN").format(quoted, columns(fields))
    json_fields = [i for i, f in enumerate(fields) if isinstance(f, models.JSONField)]
    try:
        with dest.cursor() as cur, cur.copy(query) as stream:
            for row in conversion.records(source, table, fields):
                for i in json_fields:
                    row[i] = Jsonb(row[i])
                stream.write_row(row)
    except psycopg.Error as err:
        raise CommandError(
            f"The destination rejected data for {table}. Check source values and uniqueness."
        ) from err


def copy_all(dest, source, tables, expected):
    dest.execute("SET CONSTRAINTS ALL DEFERRED")
    for table, fields in tables.items():
        if table in expected.content and expected.content[table]["rows"]:
            write_table(dest, source, table, fields)
    dest.execute("SET CONSTRAINTS ALL IMMEDIATE")
    actual = conversion.Inventory()
    old = dict(source.execute("SELECT name,seq FROM sqlite_sequence"))
    for table, fields in tables.items():
        label = sql.Identifier(table)
        if table in proof.DISCARD:
            require(
                not dest.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(label)).fetchone(),
                "Temporary access was copied.",
            )
        else:
            with dest.cursor(name="check_moved_rows") as cursor:
                cursor.itersize = (
                    3 if any(isinstance(f, models.BinaryField) for f in fields) else 250
                )
                cursor.execute(
                    sql.SQL("SELECT {} FROM {} ORDER BY id").format(columns(fields), label)
                )
                actual.add(table, fields, cursor)
            require(
                actual.content[table] == expected.content[table],
                f"Unexpected record differences in {table}.",
            )
        pk = next(f for f in fields if f.primary_key)
        if isinstance(pk, models.AutoField):
            highest = max(old.get(table, 0), actual.content.get(table, {}).get("max_id", 0))
            if highest:
                value = dest.execute(
                    "SELECT setval(pg_get_serial_sequence(%s,%s),%s,true)",
                    (table, pk.column, highest),
                ).fetchone()[0]
                require(value == highest, f"Could not advance identifiers in {table}.")
    require(actual.describe() == expected.describe(), "Converted inventory differs.")


def relocate(path, target, sha256, confirm=None, evidence=""):
    require(connection.vendor == "postgresql", "Run with a PostgreSQL maintenance connection.")
    require(
        re.fullmatch("[a-z][a-z0-9_]{0,62}", target) and not target.startswith("pg_"),
        "Choose a new lowercase database name of 1 to 63 characters.",
    )
    require(
        confirm is None or 1 <= len(evidence.strip()) <= 300,
        "Record the cutover authorization in --evidence.",
    )
    params = connection.get_connection_params()
    # Use psycopg native JSON and aware timestamps, independently of ORM decoders.
    params.pop("context", None)
    with psycopg.connect(**params, autocommit=True) as admin:
        require(not database_id(admin, target), "Target database already exists.")
        with conversion.frozen(path.absolute(), sha256) as (source, tables, meta):
            expected = conversion.inspect(source, tables)
            result = dict(
                expected.describe(),
                target=target,
                archive=sha256,
                created=meta["created"],
                source=meta["inventory"]["sha256"],
                destination=destination_fingerprint(admin),
                state="preview",
            )
            result["confirm"] = fingerprint(result)
            if confirm is None:
                return result
            require(
                confirm == result["confirm"],
                "Review the current plan for this source and destination.",
            )
            with staging(admin, target) as temp:
                with connection.execute_wrapper(prevent_unscoped_migrations):
                    initialize(temp)
                with psycopg.connect(**(params | {"dbname": temp})) as dest:
                    require(
                        dest.execute("SELECT current_database()").fetchone()[0] == temp,
                        "Connected to a different database.",
                    )
                    copy_all(dest, source, tables, expected)
                    basis = {
                        "relocation": {
                            k: v for k, v in result.items() if k not in ("workspaces", "state")
                        }
                    }
                    query = """INSERT INTO ops_instanceevent(state,ticket,evidence,basis,created_at)
                            SELECT 'paused',ticket,%s,%s,CURRENT_TIMESTAMP
                            FROM ops_instanceevent ORDER BY id DESC LIMIT 1 RETURNING id"""
                    result["event"] = dest.execute(
                        query, (evidence.strip(), Jsonb(basis))
                    ).fetchone()[0]
            result["state"] = "paused"
            return result
