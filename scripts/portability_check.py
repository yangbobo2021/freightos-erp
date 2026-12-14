#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Use two disposable PostgreSQL clusters for a synthetic transfer. Never point at live data."""

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

from postgres_check import ROOT, disposable

PACKAGE = ROOT / ".local" / "transfer-check"
ARTIFACT = "portfold.dump"
RECEIPT = "transfer.json"
DB = "portfoldqa_transfer"
FILES = (ARTIFACT, ARTIFACT + ".json")
PREPARE = """
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from ops.models import Workspace
from ops.continuity.departure import current,change
from scripts.recovery_work import generate
generate()
assert {o.name for o in Workspace.objects.all()}=={"Air drill","Ocean drill"}
assert not any(u.has_usable_password() for u in User.objects.all())
change("pause",current()["confirm"],"Synthetic isolated transfer")
assert not Session.objects.exists()
"""
CHECK = """
from django.test import Client,override_settings
from django.contrib.sessions.models import Session
from hashlib import sha256
from ops.models import Document, Enquiry, Payment, Brief
from ops.continuity.departure import current,change
from scripts.recovery_work import check,private_instance
private_instance()
assert not Session.objects.exists()
assert current()["state"]=="paused"
with override_settings(ALLOWED_HOSTS=["testserver"]):
 assert Client().get("/api/session/").status_code==503
docs=list(Document.objects.filter(kind="pod").select_related("shipment"))
assert len(docs)==3 and all(d.reviewed_by_id and sha256(d.data).hexdigest()==d.checksum and d.shipment.number.encode() in bytes(d.data) for d in docs)
assert Payment.objects.exists() and Brief.objects.filter(quote__state="won").count()==3
prior=Enquiry.objects.count()
change("resume",current()["confirm"],"Enable the isolated target for post-restore checks")
check()
assert Enquiry.objects.count()==prior+2
"""


def file_digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected an ordinary transfer artifact")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(env, *args):
    return subprocess.check_output(
        args, env=env, cwd=ROOT, text=True, stdin=subprocess.DEVNULL
    ).strip()


def own_cluster(env):
    value = run(
        env,
        "psql",
        "-XAt",
        "-d",
        "postgres",
        "-c",
        "SELECT system_identifier FROM pg_control_system()",
    )
    if not value.isdecimal():
        raise ValueError("Missing cluster identity")
    return hashlib.sha256(value.encode()).hexdigest()


def command(env, *args, active=True):
    config = dict(env, PORTFOLD_DATABASE_URL="postgresql:///" + DB) if active else env
    return run(config, sys.executable, "manage.py", *args)


def prepare(folder):
    folder.mkdir(mode=0o700)
    with disposable() as env:
        env["PORTFOLD_SECRET_KEY"] = secrets.token_urlsafe(64)
        env["PGTZ"] = "Asia/Shanghai"
        identity = own_cluster(env)
        run(env, "createdb", DB)
        command(env, "migrate", "--noinput")
        command(env, "shell", "-v", "0", "-c", PREPARE)
        command(env, "snapshot", "backup", "--output", folder / ARTIFACT)
        command(env, "snapshot", "verify", folder / ARTIFACT)
        record = dict(
            format=1, cluster=identity, files={name: file_digest(folder / name) for name in FILES}
        )
        path = folder / RECEIPT
        with path.open("x", encoding="utf8") as f:
            json.dump(record, f, sort_keys=True)
        expected = file_digest(path)
    print(f"Synthetic source stopped. Transfer SHA-256 {expected}", flush=True)
    return expected


def validate(folder, expected):
    if not expected or not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("Supply the expected transfer digest")
    if folder.is_symlink() or {p.name for p in folder.iterdir()} != {*FILES, RECEIPT}:
        raise ValueError("Unexpected transfer members")
    if file_digest(folder / RECEIPT) != expected:
        raise ValueError("Transfer receipt does not match the source job")
    record = json.loads((folder / RECEIPT).read_bytes())
    if record["format"] != 1 or not re.fullmatch("[0-9a-f]{64}", record["cluster"]):
        raise ValueError("Invalid transfer receipt")
    if record["files"] != {name: file_digest(folder / name) for name in FILES}:
        raise ValueError("Archive or inventory changed in transit")
    return record["cluster"]


def restore(folder, expected):
    origin = validate(folder, expected)
    with disposable() as env:
        env["PORTFOLD_SECRET_KEY"] = secrets.token_urlsafe(64)
        env["PGTZ"] = "America/Los_Angeles"
        if own_cluster(env) == origin:
            raise ValueError("Recovery test requires a new cluster")
        restored = command(env, "snapshot", "restore", folder / ARTIFACT, "--to", DB, active=False)
        if "Content matched" not in restored:
            raise ValueError("Missing content verification")
        command(env, "migrate", "--check")
        command(env, "shell", "-v", "0", "-c", CHECK)
    print(
        "PASS distinct PostgreSQL clusters, full inventory, paused target, 3 signed-off originals, air and sea settlements, 2 resumed corrections, AI reviews and 2 new orders."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("local", "prepare", "restore"), default="local", nargs="?")
    parser.add_argument("--expected")
    options = parser.parse_args()
    os.umask(0o077)
    base = PACKAGE.parent
    base.mkdir(exist_ok=True, mode=0o700)
    if options.step == "prepare":
        prepare(PACKAGE)
    elif options.step == "restore":
        restore(PACKAGE, options.expected)
    else:
        with tempfile.TemporaryDirectory(prefix="relocation-", dir=base) as work:
            folder = Path(work) / "proof"
            expected = prepare(folder)
            try:
                validate(folder, hashlib.sha256(b"another source").hexdigest())
            except ValueError as error:
                if "does not match" not in str(error):
                    raise
            else:
                raise AssertionError("Wrong receipt accepted")
            restore(folder, expected)


if __name__ == "__main__":
    main()
