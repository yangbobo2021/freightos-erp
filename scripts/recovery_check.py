#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""System check. Only creates named, disposable databases and synthetic records."""

import argparse
import hashlib
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
SEED = """
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.utils import timezone
from ops.accounts import initialize
from ops.models import Invitation, Enquiry, Attachment, Customer
from ops.hubs.models import Station, ServiceRun
from ops.portal.models import ClientInvite, ClientAccess
import hashlib
from ops.training import populate
from scripts.recovery_work import generate
generate()
Session.objects.all().delete()
u=User.objects.create_user('drill')
ws=initialize('Testing only',u,training=True)
populate(ws,u)
stations = [
    Station.objects.create(workspace=ws, number="ST"+str(n), code="OFF"+str(n),
        name="Station "+str(n), agent=Customer.objects.filter(workspace=ws).order_by("pk")[n], place=city, transfer=60)
    for n, city in enumerate(("CNSHA", "CNSZX"))
]
ServiceRun.objects.create(workspace=ws, number="HUB5", start=stations[0], end=stations[1],
    mode="road", carrier="Road", service="Night route", depart=timezone.now(),
    arrive=timezone.now()+timezone.timedelta(hours=9), capacity=25, weight=1200, volume=10)
raw = b"Subject: Freight inquiry\\n\\nHello"
blob = b"13 pallets"
e=Enquiry.objects.create(workspace=ws,number="IN00001",source_name="mail.eml",original=raw,source_hash=hashlib.sha256(raw).hexdigest(),body="Hello",subject="Freight inquiry")
Attachment.objects.create(workspace=ws,enquiry=e,filename="packing.txt",mime="text/plain",data=blob,checksum=hashlib.sha256(blob).hexdigest())
Session.objects.create(session_key='test',session_data='',expire_date=timezone.now())
Invitation.objects.create(workspace=ws,role='sales',digest='test',expires_at=timezone.now())
access=ClientAccess.objects.create(workspace=ws,customer=ws.customer_set.first(),creator=ws.membership_set.first(),
    number="CA-DR",username="drill-customer",contact="Customer",scope="account",permissions=["track"],until=timezone.localdate())
ClientInvite.objects.create(access=access,digest='test-client',expires_at=timezone.now())
"""
PRODUCTION_CHECK = """
from django.test import Client
from django.conf import settings
import re
client=Client(HTTP_HOST='erp.example.test')
assert not settings.DEBUG and not settings.ALLOW_SETUP
assert client.get('/api/health/').status_code==301
assert client.get('/api/health/',secure=True).json()=={'ok':True}
session=client.get('/api/session/',HTTP_X_FORWARDED_PROTO='https')
assert session.status_code==200 and not session.json()['setup']
assert session.cookies['portfold_csrf']['secure'] and 'no-store' in session['Cache-Control']
assert client.post('/api/session/',{'action':'setup'},content_type='application/json',secure=True).status_code==403
index=client.get('/',secure=True)
assert index.status_code==200
assets=re.findall(r'"/assets/([^"]+)"',b''.join(index.streaming_content).decode())
assert len(assets)>=2
for name in assets:
    response=client.get('/assets/'+name,secure=True)
    assert response.status_code==200
    response.close()
"""


def fingerprints(name, postgres):
    conn = (
        psycopg.connect(dbname=name)
        if postgres
        else sqlite3.connect(f"file:{name}?mode=ro", uri=True)
    )
    with closing(conn):
        result = {}
        tables = (
            "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
            if postgres
            else "SELECT name FROM sqlite_schema WHERE type = 'table'"
        )
        persisted = [
            v[0][4:]
            for v in conn.execute(tables)
            if re.fullmatch(r"ops_[a-z0-9_]+", v[0])
            and v[0] not in ("ops_invitation", "ops_clientinvite")
        ]
        for table in sorted(persisted):
            h = hashlib.sha256()
            n = 0
            for row in conn.execute(f"SELECT * FROM ops_{table} ORDER BY id"):
                h.update(
                    repr(tuple(bytes(v) if isinstance(v, memoryview) else v for v in row)).encode()
                )
                n += 1
            result[table] = (n, h.hexdigest())
        for data, checksum in conn.execute(
            "SELECT data,checksum FROM ops_document UNION ALL SELECT data,checksum FROM ops_attachment UNION ALL SELECT data,checksum FROM ops_paperissue UNION ALL SELECT data,checksum FROM ops_biddocument"
        ):
            assert hashlib.sha256(data).hexdigest() == checksum
        transient = [
            conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ("django_session", "ops_invitation", "ops_clientinvite")
        ]
        return result, transient


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--postgres",
        action="store_true",
        help="Use an isolated PostgreSQL test cluster selected by PGHOST/PORT/USER.",
    )
    pg = parser.parse_args().postgres
    if pg and not os.environ.get("PGHOST"):
        raise RuntimeError("Set PGHOST explicitly to the test cluster.")
    LOCAL.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LOCAL, prefix="drill-") as tmp:
        path = Path(tmp)
        source = "portfoldqa_" + secrets.token_hex(8) if pg else str(path / "source.sqlite3")
        target = source + "_restored"
        backup = str(path / "backup")
        tracked = []
        env = dict(
            os.environ,
            PORTFOLD_ENV="test",
            PORTFOLD_SANDBOX="",
            PORTFOLD_OPENAI_API_KEY="",
            PORTFOLD_DEBUG="0",
            PORTFOLD_DATABASE_URL=("postgresql:///" if pg else "sqlite:///") + source,
        )

        def run(*args, reject="", **extra):
            command = [sys.executable, "manage.py", *args]
            check = subprocess.run(
                command, cwd=ROOT, env={**env, **extra}, text=True, capture_output=True
            )
            if reject:
                if not check.returncode or reject not in check.stderr:
                    raise AssertionError(
                        f"Expected {reject!r} from {args[0]}\n{check.stderr[-600:]}"
                    )
            elif check.returncode:
                raise AssertionError(f"Command {args[0]} failed\n{check.stderr[-1600:]}")
            return check.stdout.strip()

        if pg:
            admin = psycopg.connect(dbname="postgres", autocommit=True)
            admin.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(source))
            )
            tracked.append(source)
            env.update(
                PORTFOLD_ENV="production",
                PORTFOLD_SECRET_KEY=secrets.token_urlsafe(56),
                PORTFOLD_HOSTS="erp.example.test",
                PORTFOLD_TRUST_PROXY="1",
                PORTFOLD_HSTS_PRELOAD="1",
                PORTFOLD_HSTS_SUBDOMAINS="1",
            )
        try:
            run("migrate", "--noinput")
            if pg:
                run("check", reject="PORTFOLD_SECRET_KEY", PORTFOLD_SECRET_KEY="")
                run("check", reject="PORTFOLD_HOSTS", PORTFOLD_HOSTS="*")
                run("check", reject="Use PostgreSQL", PORTFOLD_DATABASE_URL="sqlite:///:memory:")
                run("check", "--deploy", "--fail-level", "WARNING")
                run("collectstatic", "--noinput", "-v", "0", PORTFOLD_STATIC_ROOT=tmp + "/assets")
                run("shell", "-c", PRODUCTION_CHECK, PORTFOLD_STATIC_ROOT=tmp + "/assets")
            run("shell", "-c", SEED, PORTFOLD_ENV="test")
            records, transient = fingerprints(source, pg)
            assert transient == [1, 1, 1]
            assert (
                min(
                    records[t][0]
                    for t in ("document", "charge", "payment", "audit", "station", "servicerun")
                )
                > 0
            )
            run("snapshot", "backup", "--output", backup)
            assert "Verified" in run("snapshot", "verify", backup)
            run("snapshot", "backup", "--output", backup, reject="already exists")
            run("snapshot", "restore", backup, "--to", source, reject="already exists")
            restored = run("snapshot", "restore", backup, "--to", target)
            tracked.append(target)
            assert "Content matched" in restored
            assert fingerprints(target, pg) == (records, [0, 0, 0])
            run(
                "shell",
                "-c",
                "from scripts.recovery_work import check; check()",
                PORTFOLD_ENV="test",
                PORTFOLD_DATABASE_URL=("postgresql:///" if pg else "sqlite:///") + target,
            )
            assert fingerprints(target, pg)[0]["enquiry"][0] == records["enquiry"][0] + 2
            assert fingerprints(source, pg) == (records, transient)
            with open(backup, "r+b") as out:
                out.seek(-1, 2)
                last = out.read(1)[0]
                out.seek(-1, 2)
                out.write(bytes([last ^ 1]))
            run("snapshot", "restore", backup, "--to", target + "2", reject="checksum mismatch")
            exit_target = target + "_after_pause"
            if pg:
                assert not admin.execute(
                    "SELECT 1 FROM pg_database WHERE datname=%s", (exit_target,)
                ).fetchone()
                tracked.append(exit_target)
            run(
                "shell",
                "-c",
                f"from scripts.departure_check import exercise; exercise({tmp!r}, {exit_target!r})",
                PORTFOLD_ENV="test",
            )
            run(
                "shell",
                "-c",
                "from django.test import Client,override_settings\n"
                "from ops.continuity.departure import current,change\n"
                "with override_settings(ALLOWED_HOSTS=['testserver']):\n"
                " c=Client(); assert c.get('/api/session/').status_code==503\n"
                " change('resume',current()['confirm'],'Approved transition to restored host')\n"
                "from scripts.recovery_work import check; check()",
                PORTFOLD_ENV="test",
                PORTFOLD_DATABASE_URL=("postgresql:///" if pg else "sqlite:///") + exit_target,
            )
            print(
                "PASS paused restore, return receipts for separate air and sea offices, sealed state and approved resumption."
            )
            print(
                "PASS",
                ("PostgreSQL + production" if pg else "SQLite"),
                "restore, original bytes, audit, settlement, pending file corrections resumed in both offices, no overwrite, no session reuse, damaged file rejected.",
                f"{len(records)} persistent tables, {sum(v[0] for v in records.values())} rows.",
            )
        finally:
            if pg:
                for name in reversed(tracked):
                    admin.execute(
                        sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name))
                    )
                admin.close()


if __name__ == "__main__":
    main()
