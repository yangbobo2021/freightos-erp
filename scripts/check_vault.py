# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify the optional SDK contract offline using modeled requests and replies."""

import base64
import hashlib
import io
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.stub import Stubber
from django.conf import settings


def main():
    settings.configure(EVIDENCE_BUCKET="business-evidence-test", EVIDENCE_ROOT="", SANDBOX=False)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ops.adapters import vault

    uid = uuid4()
    raw = b"test copy"
    sha = hashlib.sha256(raw)
    args = (7, uid, sha.hexdigest())
    address = vault.options(*args, "s3")
    version = dict(**address, VersionId="v3")
    until = datetime.now(UTC).replace(microsecond=0) + timedelta(days=10)
    lock = {"ObjectLockMode": "COMPLIANCE", "ObjectLockRetainUntilDate": until}
    client = boto3.client("s3", region_name="us-east-1", config=Config(signature_version=UNSIGNED))
    with Stubber(client) as queue, patch.object(vault, "connection", return_value=client):
        queue.add_response(
            "put_object",
            dict(VersionId="v3"),
            dict(
                **address,
                **lock,
                Body=raw,
                IfNoneMatch="*",
                ChecksumSHA256=base64.b64encode(sha.digest()).decode(),
            ),
        )
        queue.add_response("head_object", lock, version)
        queue.add_response("get_object", dict(Body=io.BytesIO(raw)), version)
        where = vault.put(*args, raw, "s3", until)
        assert where["version"] == "v3"
        for held in (True, False):
            hold = dict(LegalHold={"Status": "ON" if held else "OFF"})
            queue.add_response("put_object_legal_hold", {}, dict(**version, **hold))
            queue.add_response("get_object_legal_hold", hold, version)
            vault.freeze(*args, where, held)
        expired = {**where, "locked_until": (until - timedelta(days=15)).isoformat()}
        queue.add_response("head_object", dict(ObjectLockLegalHoldStatus="OFF"), version)
        queue.add_response("get_object", dict(Body=io.BytesIO(raw)), version)
        queue.add_response("delete_object", dict(VersionId="v3"), version)
        vault.remove(*args, expired)
        queue.assert_no_pending_responses()
    print("S3 SDK contract verified with Stubber only. No network requests.")


if __name__ == "__main__":
    main()
