#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise a one-way SQLite to PostgreSQL cutover on disposable synthetic data."""

import hashlib
import json
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

DB = "portfoldqa_relocated"
SEED = """
from scripts.recovery_check import SEED
exec(SEED)
from datetime import date
from decimal import Decimal
from django.contrib.auth.models import Group,Permission
from ops.models import Charge
group = Group.objects.create(name="Document review")
group.permissions.add(Permission.objects.order_by("pk").first())
u.groups.add(group)
client=Customer.objects.create(workspace=ws, name="東京連絡事務所", aliases=["海運🚢", "Tokyo"], number="CU-JP")
Charge.objects.create(workspace=ws,number="AC-KWD",service_customer=client,party=client.name,item="Documents",direction="AR",currency="KWD",amount=Decimal("354.127"),due_on=date(2028,2,29),directory={"tags":["入账",3,1.75],"ok":True,"unknown":None})
Customer.objects.create(pk=230001,workspace=ws,name="Retired deposit account",number="CU-DELETED").delete()
"""
PAUSE = """
from ops.continuity.departure import current,change
from scripts.recovery_work import private_instance
private_instance()
change("pause",current()["confirm"],"Authorize synthetic cutover")
"""
TRIAL = """
from django.test import override_settings
from ops.continuity.departure import current,change
from scripts.recovery_work import private_instance
private_instance()
with override_settings(SANDBOX="isolated",OPENAI_API_KEY=""):
 change("resume",current()["confirm"],"Restart test space")
 change("pause",current()["confirm"],"Pause test space")
"""
CHECK = """
import os
from decimal import Decimal
from datetime import date
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.test import Client,override_settings
from ops.models import Charge,Customer,Workspace,Invitation,InstanceEvent
from ops.portal.models import ClientInvite,ClientAccess
from ops.continuity.departure import current,change
from scripts.recovery_work import private_instance, check
private_instance()
status=current()
assert status["state"]=="paused" and not any(status["temporary"].values())
transfer=InstanceEvent.objects.get(pk=status["event"])
assert transfer.evidence == "Synthetic release 1" and transfer.basis["relocation"]["content_sha256"]==os.environ["EXPECTED_CONTENT"]
assert not any(m.objects.exists() for m in (Invitation,ClientInvite,Session))
assert ClientAccess.objects.get(username="drill-customer").permissions == ["track"]
assert User.objects.get(username="drill").groups.get().permissions.count()==1
with override_settings(ALLOWED_HOSTS=["testserver"]):
 assert Client().get("/api/session/").status_code==503
ws=Workspace.objects.get(training=True)
assert Workspace.objects.filter(training=False).count()==2
line=Charge.objects.get(workspace=ws,number="AC-KWD")
assert line.amount==Decimal("354.127") and line.due_on==date(2028,2,29)
assert line.service_customer.aliases==["海運🚢","Tokyo"]
assert line.directory=={"tags":["入账",3,1.75],"ok":True,"unknown":None}
change("resume",status["confirm"],"Verified synthetic release")
assert Customer.objects.create(workspace=ws,name="New account",number="CU-NEW").pk==230002
check()
"""
INTERRUPT = """
from unittest.mock import patch
from ops.continuity import relocate
from pathlib import Path
from django.core.management.base import CommandError
import os
normal=relocate.copy_all
def interrupted(*args):
 normal(*args)
 raise CommandError("Synthetic interruption after row checks")
with patch.object(relocate,"copy_all",interrupted):
 try:
  relocate.relocate(Path(os.environ["INPUT"]),os.environ["TARGET"],os.environ["EXPECTED"],os.environ["PREVIEW"],"Synthetic retry")
 except CommandError as exc:
  assert str(exc)=="Synthetic interruption after row checks", str(exc)
 else:
  raise RuntimeError("Interrupted copy published")
"""


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(env, *args, reject=None):
    result = subprocess.run(
        [sys.executable, "manage.py", *args],
        env=env,
        text=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )
    if reject and result.returncode and reject in result.stderr:
        return
    if reject or result.returncode:
        raise RuntimeError(
            f"Unexpected {args[0]} result ({result.returncode}) {result.stderr[-900:]}"
        )
    return result.stdout.strip()


def prove(env, folder):
    from portability_check import run as external

    source = folder / "source.sqlite3"
    local = dict(env, PORTFOLD_DATABASE_URL=f"sqlite:///{source}")

    def backup(name):
        copy = folder / name
        run(local, "snapshot", "backup", "--output", copy)
        return ["relocate", copy, "--sha256", digest(copy), "--to", DB]

    def databases():
        return external(
            env,
            "psql",
            "-XAt",
            "-d",
            "postgres",
            "-c",
            "SELECT datname,oid FROM pg_database ORDER BY datname",
        )

    original = databases()
    run(local, "migrate", "--noinput")
    run(local, "shell", "-v", "0", "-c", SEED)
    active = backup("active")
    run(env, *active, reject="Pause the source")
    run(local, "shell", "-v", "0", "-c", PAUSE)
    ready = backup("paused")
    snapshot = ready[1]
    original_db = digest(source)
    preview = json.loads(run(env, *ready))
    assert preview["state"] == "preview" and preview["rows"] > 1000 and preview["files"] >= 17
    offices = {w["name"]: w for w in preview["workspaces"]}
    assert len(offices) == 3 and offices["Testing only"]["training"]
    assert any(
        item["currency"] == "KWD" and item["amount"] == "354.127"
        for item in offices["Testing only"]["charge_lines"]
    )
    assert (
        offices["Air drill"]["counts"]["shipment"] == 2
        and offices["Ocean drill"]["counts"]["shipment"] == 1
    )
    run(env, *ready[:-1], "portfoldcheck", reject="Target database already exists")
    run(env, *ready[:3], "0" * 64, "--to", DB, reject="matching local backup")
    token = preview["confirm"]
    run(env, *ready, "--confirm", token, reject="authorization")
    confirm = ["--confirm", token, "--evidence", "Synthetic release 1"]
    run(env, *ready[:-1], DB + "_other", *confirm, reject="Review the current plan")
    assert databases() == original
    run(
        dict(env, INPUT=str(snapshot), TARGET=DB, EXPECTED=digest(snapshot), PREVIEW=token),
        "shell",
        "-v",
        "0",
        "-c",
        INTERRUPT,
    )
    assert databases() == original
    print(
        "PASS paused cutover preview, source and destination review, interrupted staging isolated.",
        flush=True,
    )
    saved = json.loads(run(env, *ready, *confirm))
    assert saved == dict(preview, state="paused", event=2)
    run(env, *ready, *confirm, reject="Target database already exists")
    restored = dict(
        env, PORTFOLD_DATABASE_URL=f"postgresql:///{DB}", EXPECTED_CONTENT=saved["content_sha256"]
    )
    run(restored, "migrate", "--check")
    run(restored, "shell", "-v", "0", "-c", CHECK)
    assert digest(source) == original_db and digest(snapshot) == ready[3]
    print(
        f"PASS {saved['tables']} tables, {saved['rows']} rows, {saved['files']} originals, permissions, deleted ID, KWD, air and sea orders, AI reviews and new intake.",
        flush=True,
    )
    # Only alter our synthetic input after confirming that the original was left unchanged.
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(source)) as db:
        with db:
            db.execute(
                "UPDATE ops_charge SET directory=? WHERE number='AC-KWD'",
                ('{"tag":"first","tag":"second"}',),
            )
        run(env, *backup("duplicate")[:-1], DB + "_dup", reject="column directory")
        with db:
            db.execute("UPDATE ops_charge SET directory='{}' WHERE number='AC-KWD'")
            db.execute("UPDATE ops_charge SET amount=354.1278 WHERE number='AC-KWD'")
        run(env, *backup("precision")[:-1], DB + "_bad", reject="column amount")
        with db:
            db.execute("UPDATE ops_charge SET amount=354.127 WHERE number='AC-KWD'")
            db.execute(
                "UPDATE ops_charge SET created_at='2028-02-29 03:42:18.8912469' WHERE number='AC-KWD'"
            )
        run(env, *backup("time")[:-1], DB + "_time", reject="column created_at")
        with db:
            db.execute(
                "UPDATE ops_charge SET created_at='2028-02-29 03:42:18.891246' WHERE number='AC-KWD'"
            )
        run(local, "shell", "-v", "0", "-c", TRIAL)
        run(env, *backup("trial")[:-1], DB + "_trial", reject="sandbox")
        with db:
            db.execute(
                "DELETE FROM django_migrations WHERE id=(SELECT max(id) FROM django_migrations)"
            )
        run(env, *backup("earlier")[:-1], DB + "_earlier", reject="Apply all migrations")
    with snapshot.open("r+b") as f:
        byte = f.read(1)
        f.seek(0)
        f.write(bytes([byte[0] ^ 1]))
    run(env, *ready[:-1], DB + "_damaged", reject="checksum mismatch")
    assert len(databases().splitlines()) == len(original.splitlines()) + 1
    print(
        "PASS rejected trial, imprecise amounts and times, duplicate keys, wrong release and damaged input without publication."
    )


def main():
    from postgres_check import ROOT, disposable

    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    with (
        disposable() as env,
        tempfile.TemporaryDirectory(prefix="drill-move-", dir=ROOT / ".local") as home,
    ):
        env.update(PORTFOLD_SECRET_KEY=secrets.token_urlsafe(64), PGTZ="America/New_York")
        prove(env, Path(home))


if __name__ == "__main__":
    main()
