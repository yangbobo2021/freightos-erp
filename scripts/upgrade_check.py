#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare a real partial upgrade and a new installation in disposable databases."""

import argparse
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from time import monotonic

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
LEGACY = "0025_trade_dossiers"
COMBINED = "0001_squashed_0157"


def old_orders(connection):
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.loader import MigrationLoader

    executor = MigrationExecutor(connection)
    # Only the initial population step asks for the original, unsquashed history.
    executor.loader = MigrationLoader(connection, replace_migrations=False)
    targets = [n for n in executor.loader.graph.leaf_nodes() if n[0] != "ops"]
    apps = executor.migrate([*targets, ("ops", LEGACY)]).apps
    actor = apps.get_model("auth", "User").objects.create(username="sales", password="!")
    ws = apps.get_model("ops", "Workspace").objects.create(name="Ocean office")

    def insert(model, **kw):
        return apps.get_model("ops", model).objects.create(workspace=ws, **kw)

    member = insert("Membership", user=actor, role="admin")
    client = insert("Customer", number="AC1", name="Shipping client")
    insert(
        "Enquiry",
        number="E1",
        customer=client,
        subject="Legacy ocean enquiry",
        body="Original request",
        fields={"mode": "ocean"},
        source_hash="a" * 64,
    )
    lane = dict(customer=client, origin="CNSHA", destination="DEHAM", equipment="40HQ", quantity=1)
    quote = insert(
        "Quote",
        number="Q1",
        **lane,
        carrier="Bridge Line",
        currency="KWD",
        buy="110.23",
        sell="175.47",
        valid_until=date(2026, 1, 31),
    )
    job = insert("Shipment", number="S1", **lane, quote=quote, customer_name=client.name)
    charge = insert(
        "Charge",
        number="C1",
        shipment=job,
        direction="AR",
        currency="KWD",
        item="Freight",
        party=client.name,
        amount="175.47",
        state="invoiced",
        invoice="LEGACY-01",
        due_on=date(2026, 1, 20),
    )
    insert(
        "Payment",
        charge=charge,
        actor=member,
        amount="70.11",
        reference="Bank receipt",
        paid_on=date(2026, 1, 10),
    )


def apply(legacy, identity):
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.recorder import MigrationRecorder

    from ops.billing.models import AccountEntry
    from ops.models import Charge, Quote, Workspace
    from ops.ownership.inspection import inspect_office
    from ops.ownership.models import DutyRoster, DutySpan
    from ops.rfq.models import RfqEvent, RfqFile

    assert not settings.PRODUCTION and os.getenv("PORTFOLD_ENV") == "test"
    assert connection.settings_dict["NAME"] == identity
    assert Path(identity).name.startswith("portfoldupgrade_")
    history = MigrationRecorder(connection)
    assert not history.has_table()
    if legacy:
        old_orders(connection)
        assert ("ops", LEGACY) in history.applied_migrations()
        assert ("ops", COMBINED) not in history.applied_migrations()
    execution = MigrationExecutor(connection)
    plan = [
        m.name
        for m, back in execution.migration_plan(execution.loader.graph.leaf_nodes())
        if m.app_label == "ops" and not back
    ]
    assert plan[0].startswith("0026_") if legacy else plan[0] == COMBINED
    print(
        f"Start {'partial upgrade' if legacy else 'new installation'}: {len(plan)} Portfold migrations",
        flush=True,
    )
    started = monotonic()
    call_command("migrate", interactive=False, verbosity=0)
    print(f"Applied in {monotonic() - started:.2f}s", flush=True)
    applied = history.applied_migrations()
    assert ("ops", COMBINED) in applied and ("ops", "0157_packing_lineage") in applied
    if legacy:
        assert Workspace.objects.get().retained_extensions
        assert Quote.objects.get().precisions == {"*": 2}
        assert Charge.objects.get().amount == Decimal("175.470")
        ledger = dict(AccountEntry.objects.values_list("event", "delta"))
        assert ledger == dict(invoice=Decimal("175.470"), payment=Decimal("-70.110")), ledger
        assert sum(ledger.values()) == Decimal("105.36")
    else:
        assert not Workspace.objects.exists()
    call_command("migrate", interactive=False, verbosity=0)
    assert history.applied_migrations().keys() == applied.keys()
    if legacy:
        assert AccountEntry.objects.count() == 2
        case = RfqFile.objects.select_related("enquiry").get()
        assert (case.enquiry.number, case.enquiry.body, case.enquiry.source_hash) == (
            "E1",
            "Original request",
            "a" * 64,
        )
        assert case.enquiry.workspace_id == case.workspace_id
        assert case.rule == {"legacy": True}
        assert not any(
            (
                case.owner_id,
                case.reply_due,
                case.initial_due,
                case.price_due,
                case.contacted_at,
                case.next_at,
            )
        )
        assert not RfqEvent.objects.exists()
        duty = DutySpan.objects.get(
            workspace_id=case.workspace_id, resource="enquiry", target=case.enquiry_id
        )
        roster = DutyRoster.objects.get(workspace_id=case.workspace_id)
        assert duty.owner_id == roster.primary_id and duty.owner.active
        assert duty.partial and duty.until is None and duty.capacity == "dispatch"
        assert duty.phase_at == duty.since and duty.dispatch_by > duty.since
        assert duty.source_due is None
        result = inspect_office(case.enquiry.workspace)
        assert result["ok"], result["examples"]
        print(
            "Preserved the original enquiry and customer terms. Verified named dispatch from takeover."
        )
    check = MigrationExecutor(connection)
    assert not check.migration_plan(check.loader.graph.leaf_nodes())


def sqlite_structure(db):
    def elements(sql):
        # Compare fields and constraints independent of their physical column order.
        depth = 0
        terms = []
        start = sql.index("(") + 1
        for i, c in enumerate(sql[start:-1], start):
            if c == "(":
                depth += 1
            if c == ")":
                depth -= 1
            if c == "," and not depth:
                terms.append(sql[start:i].strip())
                start = i + 1
        terms.append(sql[start:-1].strip())
        return sorted(terms)

    data = {}
    for kind, name, ddl in db.execute(
        "SELECT type,name,sql FROM sqlite_schema WHERE tbl_name LIKE 'ops_%' AND sql IS NOT NULL"
    ):
        if kind == "table":
            data[kind, name] = elements(ddl)
            data["columns", name] = sorted(
                row[1:] for row in db.execute(f'PRAGMA table_xinfo("{name}")')
            )
            data["keys", name] = sorted(
                row[2:] for row in db.execute(f'PRAGMA foreign_key_list("{name}")')
            )
        elif kind == "index":
            data[kind, name] = ddl
    assert not db.execute("pragma foreign_key_check").fetchone()
    return data


def pg_structure(db):
    data = {}
    for table, column, *attributes in db.execute("""
        SELECT c.relname, a.attname, format_type(a.atttypid,a.atttypmod), a.attnotnull,
            pg_get_expr(d.adbin,d.adrelid), a.attidentity, a.attgenerated, a.attcollation
        FROM pg_attribute a
        JOIN pg_class c ON c.oid=a.attrelid
        LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
        WHERE c.relnamespace='public'::regnamespace AND c.relkind='r'
        AND a.attnum>0 AND NOT a.attisdropped AND c.relname LIKE 'ops_%'
    """):
        data["table", table] = True
        data["column", table, column] = attributes
    for table, name, definition in db.execute("""
        SELECT t.relname,c.conname,pg_get_constraintdef(c.oid)
        FROM pg_constraint c JOIN pg_class t ON c.conrelid=t.oid
        WHERE t.relnamespace='public'::regnamespace AND t.relname LIKE 'ops_%'
    """):
        data["constraint", table, name] = definition
    for name, definition in db.execute("""
        SELECT indexname,indexdef FROM pg_indexes WHERE schemaname='public' AND tablename LIKE 'ops_%'
    """):
        data["index", name] = definition
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true")
    pg = parser.parse_args().postgres
    if pg and not os.environ.get("PGHOST", "").startswith("/"):
        raise RuntimeError("Use an isolated local PostgreSQL test socket.")
    os.umask(0o077)
    LOCAL.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=LOCAL, prefix="upgrade-") as directory:
        results = []
        for existing in (True, False):
            suffix = "portfoldupgrade_" + secrets.token_hex(8)
            name = suffix if pg else str(Path(directory) / (suffix + ".sqlite3"))
            database = ("postgresql:///" if pg else "sqlite:///") + name
            env = {k: v for k, v in os.environ.items() if not k.startswith("PORTFOLD_")}
            env.update(
                PORTFOLD_ENV="test",
                PORTFOLD_DATABASE_URL=database,
                PORTFOLD_OPENAI_API_KEY="",
                DJANGO_SETTINGS_MODULE="portfold.settings",
            )
            if pg:
                with psycopg.connect(dbname="postgres", autocommit=True) as admin:
                    admin.execute(
                        sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(
                            sql.Identifier(name)
                        )
                    )
            try:
                subprocess.run(
                    [
                        sys.executable,
                        "manage.py",
                        "shell",
                        "-v",
                        "0",
                        "-c",
                        f"from scripts.upgrade_check import apply;apply({existing},{name!r})",
                    ],
                    env=env,
                    cwd=ROOT,
                    check=True,
                )
                with closing(psycopg.connect(dbname=name) if pg else sqlite3.connect(name)) as db:
                    results.append(pg_structure(db) if pg else sqlite_structure(db))
            finally:
                if pg:
                    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
                        admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
        old, current = results
        differences = sorted(
            key for key in old.keys() | current.keys() if old.get(key) != current.get(key)
        )
        if differences:
            for key in differences[:6]:
                print(key, str(old.get(key))[:160], str(current.get(key))[:160])
            raise AssertionError(
                f"{len(differences)} differences between upgraded and new structures."
            )
        count = sum(1 for key in current if key[0] == "table")
        assert count >= 417
        print(f"PASS {count} tables and constraints, repeatable upgrade and KWD 105.36 balance.")


if __name__ == "__main__":
    main()
