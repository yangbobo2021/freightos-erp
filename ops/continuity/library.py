# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Private, source-bound collections of independently restorable snapshot pairs."""

import fcntl
import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
from django.conf import settings
from django.core.management.base import CommandError
from django.db import connection

from . import archive
from .proof import encode


def now():
    return datetime.now(UTC)


def fingerprint(value):
    return hashlib.sha256(encode(value)).hexdigest()


def source():
    """Prevent one maintenance job from rotating another instance's backup set."""
    if archive.engine() == "sqlite3":
        file = Path(settings.DATABASES["default"]["NAME"]).resolve(strict=True)
        info = file.stat()
        return fingerprint(["sqlite", str(file), info.st_dev, info.st_ino])
    with psycopg.connect(**connection.get_connection_params()) as db:
        identity = db.execute(
            "SELECT oid FROM pg_database WHERE datname=current_database()"
        ).fetchone()[0]
        return fingerprint(["postgresql", db.info.host, db.info.port, db.info.dbname, identity])


def require(value, explanation):
    if not value:
        raise CommandError(explanation)


def private(path, directory=False):
    item = path.lstat()
    require(
        (
            stat.S_ISDIR(item.st_mode)
            if directory
            else stat.S_ISREG(item.st_mode) and item.st_nlink == 1
        )
        and not item.st_mode & 0o077,
        "Use a private directory and ordinary private files.",
    )


def validate(policy):
    require(isinstance(policy, dict) and policy.get("version") == 1, "Unknown backup policy.")
    require(
        archive.engine() == policy.get("engine") and policy.get("source") == source(),
        "This plan belongs to a different database. Start a separate backup plan.",
    )
    require(re.fullmatch("[0-9a-f]{32}", str(policy.get("id", ""))), "Invalid plan identity.")
    for field, maximum in (
        ("hours", 8760),
        ("days", 36500),
        ("minimum", 100000),
        ("drill_days", 36500),
    ):
        require(
            type(policy.get(field)) is int and 1 <= policy[field] <= maximum,
            f"Set {field} between 1 and {maximum}.",
        )


def create(root, *, hours, days, minimum, drill_days):
    policy = dict(
        version=1,
        id=uuid4().hex,
        source=source(),
        engine=archive.engine(),
        hours=hours,
        days=days,
        minimum=minimum,
        drill_days=drill_days,
        created=now().isoformat(),
    )
    validate(policy)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "copies").mkdir(mode=0o700)
    with archive.reserve(root / "activity.jsonl") as events:
        events.write(encode({"policy": fingerprint(policy)}) + b"\n")
    with archive.reserve(root / "policy.json") as output:
        output.write(encode(policy) + b"\n")
    return policy


@dataclass
class Member:
    name: str
    created: datetime
    sha256: str
    manifest: str
    size: int
    held: bool = False
    exercised: datetime | None = None
    retiring: bool = False
    error: str = ""


class Library:
    def __init__(self, root, stream):
        self.root = root
        self.stream = stream
        self.folder = root / "copies"
        self.policy = json.loads((root / "policy.json").read_text())
        validate(self.policy)
        self.head = fingerprint(self.policy)
        self.members = {}
        self.clock = now()
        self.interval = timedelta(hours=self.policy["hours"])
        self.drill = timedelta(days=self.policy["drill_days"])
        require(
            json.loads(stream.readline()) == {"policy": self.head},
            "Policy and activity log differ.",
        )
        for line in stream:
            self.replay(json.loads(line))
        require(
            not self.members or self.clock >= max(x.created for x in self.members.values()),
            "Clock precedes a saved copy. Check the clock.",
        )

    def replay(self, record):
        require(record.get("previous") == self.head, "Check backup activity order.")
        name = record["name"]
        require(
            re.fullmatch(r"[0-9]{8}T[0-9]{12}Z-[a-f0-9]{12}\.(?:dump|sqlite3)", name),
            "Unexpected managed name.",
        )
        at = datetime.fromisoformat(record["at"])
        require(at.tzinfo and at <= self.clock, "Check the system clock and backup activity dates.")
        action = record["action"]
        if action == "save":
            require(name not in self.members, "Duplicate backup identity.")
            self.members[name] = Member(
                name, at, record["sha256"], record["manifest"], record["size"]
            )
        elif action == "exercise":
            # Testing a historical point remains useful but cannot renew current coverage.
            item = self.members[name]
            if timedelta(0) <= at - item.created <= self.interval:
                item.exercised = at
        elif action in ("hold", "release"):
            self.members[name].held = action == "hold"
        elif action == "retiring":
            self.members[name].retiring = True
        elif action == "removed":
            require(self.members[name].retiring, "Missing retention decision.")
            del self.members[name]
        else:
            raise CommandError("Unknown backup activity.")
        self.head = fingerprint(record)

    def log(self, action, name, **details):
        record = dict(
            action=action, name=name, at=self.clock.isoformat(), previous=self.head, **details
        )
        self.replay(record)
        self.stream.write(encode(record) + b"\n")
        self.stream.flush()
        os.fsync(self.stream.fileno())

    def item(self, name=None):
        if name:
            require(name in self.members, "Use an archive name from this plan.")
            return self.members[name]
        require(self.members, "No backup to restore. Run the plan first.")
        return list(self.members.values())[-1]

    def check(self, item, full=False):
        require(
            not item.retiring, "Interrupted removal. Check the activity log and remaining files."
        )
        path = self.folder / item.name
        private(path)
        private(archive.manifest(path))
        require(item.manifest == archive.digest(archive.manifest(path)), "Changed inventory.")
        info = archive.verify(path) if full else archive.metadata(path)
        require(
            info["version"] == 2
            and info.get("repository") == self.policy["id"]
            and info["engine"] == self.policy["engine"]
            and info["created"] == item.created.isoformat()
            and info["size"] == item.size
            and info["sha256"] == item.sha256,
            "Copy and activity log differ.",
        )
        return path

    def inspect(self, full=False):
        for item in self.members.values():
            try:
                self.check(item, full)
            except (CommandError, ValueError, OSError) as error:
                item.error = str(error)
            else:
                item.error = ""

    def save(self, force=False):
        if self.members and not force:
            item = self.item()
            if self.clock < item.created + self.interval:
                try:
                    self.check(item, full=True)
                except (CommandError, ValueError, OSError):
                    pass
                else:
                    return None
        suffix = "dump" if archive.engine() == "postgresql" else "sqlite3"
        name = f"{self.clock:%Y%m%dT%H%M%S%fZ}-{uuid4().hex[:12]}.{suffix}"
        path = archive.backup(self.folder / name, stamp=self.clock, owner=self.policy["id"])
        info = archive.verify(path)
        self.log(
            "save",
            name,
            sha256=info["sha256"],
            manifest=archive.digest(archive.manifest(path)),
            size=info["size"],
        )
        return name

    def exercise(self, target, name=None):
        item = self.item(name)
        path = self.check(item)
        if archive.engine() == "sqlite3":
            require(
                not Path(target).resolve().is_relative_to(self.root.resolve()),
                "Restore exercises outside the backup repository.",
            )
        info = archive.restore(path, target)
        require(info["sha256"] == item.sha256, "Unexpected restore source.")
        proof = info["inventory"]
        certificate = dict(
            name=item.name,
            verified=proof["sha256"],
            tables=len(proof["tables"]),
            rows=proof["rows"],
            files=proof["files"],
        )
        self.log("exercise", target=fingerprint(str(target)), **certificate)
        return {**certificate, "counts_for_schedule": item.exercised == self.clock}

    def hold(self, name, reason, flag):
        item = self.item(name)
        require(item.held != flag, "Hold state already matches the request.")
        self.log("hold" if flag else "release", name, reason=reason)


@contextmanager
def opened(root):
    private(root, True)
    private(root / "copies", True)
    private(root / "activity.jsonl")
    private(root / "policy.json")
    with (root / "activity.jsonl").open("a+b") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise CommandError("Another backup operation is running. Retry later.") from error
        stream.seek(0)
        try:
            yield Library(root, stream)
        except (KeyError, TypeError, AttributeError) as error:
            raise CommandError("Invalid activity record. Check this backup plan.") from error
