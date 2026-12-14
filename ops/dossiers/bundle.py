# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Build a checked handover package with hashes and no workspace-only notes."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from django.utils import timezone

from ..access import Conflict
from ..boards.freight import ensure
from ..files import TYPES
from .service import check


def archive(p):
    h = check(p, timezone.localdate())
    snapshot = h.snapshot
    rows = [x for x in snapshot["contents"]["items"] if x["item"] in snapshot["included"]]
    manifest = {
        "batch": p.number,
        "revision": h.revision,
        "recipient": p.recipient,
        "shipment": p.shipment.number,
        "files": [],
    }
    ensure(rows, "没有待导出的文件。")
    out = SpooledTemporaryFile(max_size=4 * 1024 * 1024, mode="w+b")
    try:
        with ZipFile(out, "w", compression=ZIP_DEFLATED) as bundle:
            for n, row in enumerate(rows, 1):
                f = p.shipment.documents.get(pk=row["document"])
                if f.version != row["version"] or sha256(f.data).hexdigest() != row["checksum"]:
                    raise Conflict("原件或校验值变化，请重新复核。")
                extension = Path(f.filename).suffix.lower()
                if extension not in TYPES or TYPES[extension] != f.mime:
                    extension = next((k for k, v in TYPES.items() if v == f.mime), ".bin")
                name = f"{n:03d}-{row['number']}{extension}"
                bundle.writestr(name, bytes(f.data))
                manifest["files"].append(
                    {
                        "path": name,
                        "filename": f.filename,
                        **({"country": row["country"]} if row.get("country") else {}),
                        **{
                            k: row[k]
                            for k in (
                                "name",
                                "kind",
                                "originals",
                                "copies",
                                "checksum",
                                "certificate",
                            )
                        },
                    }
                )
            bundle.writestr(
                "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode()
            )
        out.seek(0)
        return out, "application/zip"
    except Exception:
        out.close()
        raise
