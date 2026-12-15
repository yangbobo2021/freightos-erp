# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Fail closed on an unreadable archive. Callers never supply an object name."""

import base64
import hashlib
import os
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.conf import settings


class StorageError(Exception):
    pass


def enabled():
    if settings.SANDBOX:
        return ("database",)
    names = ["database"]
    root = settings.EVIDENCE_ROOT
    if root and Path(root).is_absolute() and Path(root).is_dir():
        names.append("files")
    if settings.EVIDENCE_BUCKET:
        try:
            import boto3  # noqa: F401
        except ImportError:
            return tuple(names)
        names.append("s3")
    return tuple(names)


def verify(raw, sha):
    if hashlib.sha256(raw).hexdigest() != sha:
        raise StorageError("Content digest mismatch.")
    return raw


def write_once(path, raw):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent) as fp:
        fp.write(raw)
        fp.flush()
        os.fsync(fp.fileno())
        try:
            os.link(fp.name, path)
        except FileExistsError:
            # Another run may have uploaded this exact version before a database rollback.
            pass
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def connection():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        config=Config(
            connect_timeout=5,
            read_timeout=20,
            retries={"mode": "standard", "total_max_attempts": 2},
        ),
    )


def options(workspace, uid, sha, storage):
    if storage not in enabled():
        raise StorageError("Storage is not configured.")
    key = f"portfold/{workspace}/{uid}/{sha}"
    if storage == "files":
        root = Path(settings.EVIDENCE_ROOT).resolve()
        path = root / key
        if path.resolve() != path:
            raise StorageError("Unexpected archive location.")
        return path
    return dict(Bucket=settings.EVIDENCE_BUCKET, Key=key)


def put(workspace, uid, sha, raw, storage, until=None, held=False):
    verify(raw, sha)
    target = options(workspace, uid, sha, storage)
    location = dict(storage=storage)
    if storage == "files":
        if until:
            raise StorageError("Immutability requires Object Lock.")
        write_once(target, raw)
    elif storage == "s3":
        client = connection()
        extra = {}
        if until:
            extra = dict(ObjectLockMode="COMPLIANCE", ObjectLockRetainUntilDate=until)
            if held:
                extra["ObjectLockLegalHoldStatus"] = "ON"
        try:
            result = client.put_object(
                **target,
                **extra,
                Body=raw,
                IfNoneMatch="*",
                ChecksumSHA256=base64.b64encode(bytes.fromhex(sha)).decode(),
            )
            version = result.get("VersionId")
        except Exception as exc:
            code = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code != 412:
                raise StorageError("Object creation failed.") from exc
            version = client.head_object(**target).get("VersionId")
        if not version or version == "null":
            raise StorageError("Require bucket versioning.")
        location["version"] = version
        if until:
            found = client.head_object(**target, VersionId=version)
            locked = found.get("ObjectLockRetainUntilDate")
            if (
                found.get("ObjectLockMode") != "COMPLIANCE"
                or not locked
                or locked < until
                or held
                and found.get("ObjectLockLegalHoldStatus") != "ON"
            ):
                raise StorageError("Retention not confirmed.")
            location["locked_until"] = locked.isoformat()
    else:
        raise StorageError("Unknown destination.")
    if get(workspace, uid, sha, location) != raw:
        raise StorageError("Read-back failed.")
    return location


def get(workspace, uid, sha, location):
    storage = location["storage"]
    target = options(workspace, uid, sha, storage)
    if storage == "files":
        data = target.read_bytes()
    elif storage == "s3":
        response = connection().get_object(**target, VersionId=location["version"])
        with closing(response["Body"]) as fp:
            data = fp.read()
    else:
        raise StorageError("Unknown source.")
    return verify(data, sha)


def freeze(workspace, uid, sha, location, held):
    if "locked_until" not in location:
        return
    target = options(workspace, uid, sha, "s3")
    status = "ON" if held else "OFF"
    client = connection()
    address = dict(**target, VersionId=location["version"])
    client.put_object_legal_hold(**address, LegalHold={"Status": status})
    if client.get_object_legal_hold(**address).get("LegalHold", {}).get("Status") != status:
        raise StorageError("Hold status not confirmed.")


def remove(workspace, uid, sha, location):
    # Only for a durably approved, expired disposal. Never delete by unversioned bucket key.
    storage = location["storage"]
    target = options(workspace, uid, sha, storage)
    if storage == "files":
        if target.exists():
            verify(target.read_bytes(), sha)
            target.unlink()
    elif storage == "s3":
        if (locked := location.get("locked_until")) and datetime.fromisoformat(
            locked
        ) > datetime.now(UTC):
            raise StorageError("Retention is active.")
        client = connection()
        address = dict(**target, VersionId=location["version"])
        try:
            present = client.head_object(**address)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code == 404:
                return
            raise
        if present.get("ObjectLockLegalHoldStatus") == "ON":
            raise StorageError("Hold is active.")
        get(workspace, uid, sha, location)
        result = client.delete_object(**address)
        if result.get("VersionId") != location["version"]:
            raise StorageError("Disposal not confirmed.")
    else:
        raise StorageError("Unknown source.")
