#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Verify an office return and read JSON Lines with Python 3.11+ only."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from zipfile import BadZipFile, ZipFile

VERSION = "portfold-handback-v1"
NAME = re.compile(r"[a-z][a-z0-9_]*")
HEX = re.compile(r"[a-f0-9]{64}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_proof(z, ref, path):
    require(isinstance(ref, dict) and ref["path"] == path, "Invalid file reference")
    require(z.getinfo(path).file_size == ref["bytes"], "File length differs: " + path)
    with z.open(path) as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    require(digest == ref["sha256"], "File checksum differs: " + path)


def verify(z):
    # Temporary SQLite holds integer references only. Keep this bounded in memory
    # even for a large dossier, and allow forward and circular references.
    with closing(sqlite3.connect("")) as db:
        for table in ("records", "refs"):
            db.execute(
                f"CREATE TABLE {table}(model TEXT, id INTEGER, PRIMARY KEY(model,id)) WITHOUT ROWID"
            )
        result = verify_members(z, db)
        unresolved = db.execute(
            "SELECT refs.model FROM refs LEFT JOIN records USING(model,id) WHERE records.id IS NULL LIMIT 1"
        ).fetchone()
        if unresolved:
            raise ValueError("Dangling or foreign record reference: " + unresolved[0])
        return result


def verify_members(z, db):
    info = z.infolist()
    names = {x.filename for x in info}
    require(len(names) == len(info), "Duplicate ZIP member")
    require(z.getinfo("manifest.json").file_size <= 16 * 1024 * 1024, "Manifest too large")
    record = json.loads(z.read("manifest.json"))
    require(record["format"] == VERSION, "Unsupported handback format")
    ws = record["workspace"]["id"]
    require(type(ws) is int and ws > 0, "Invalid workspace")
    fields = record["tables"]
    require(
        {"workspace", "audit", "actor", "membership", "charge", "document"} <= fields.keys(),
        "Incomplete business schema",
    )
    expected = {"manifest.json"}
    counts = {"rows": 0, "files": 0, "bytes": 0}
    scope = 0
    audit = False
    for model, table in fields.items():
        require(NAME.fullmatch(model), "Invalid table name")
        path = f"records/{model}.jsonl"
        expected.add(path)
        columns = table["fields"]
        require("id" in columns and all(NAME.fullmatch(c) for c in columns), "Invalid field names")
        binary = [c for c, v in columns.items() if v["type"] == "BinaryField"]
        links = {k: v["references"] for k, v in columns.items() if "references" in v}
        for definition in columns.values():
            require(
                "references" not in definition or definition["references"] in fields,
                "Unknown reference",
            )
        total = 0
        previous = 0
        proof = hashlib.sha256()
        with z.open(path) as data:
            for line in data:
                proof.update(line)
                row = json.loads(line)
                require(row.keys() == columns.keys(), "Wrong record shape: " + model)
                pk = row["id"]
                require(type(pk) is int and pk > previous, "Unordered record identifiers: " + model)
                previous = pk
                db.execute("INSERT INTO records VALUES (?,?)", (model, pk))
                for col, target in links.items():
                    value = row[col]
                    if value is None and columns[col]["nullable"]:
                        continue
                    require(
                        type(value) is int and value > 0, "Invalid reference: " + model + "." + col
                    )
                    db.execute("INSERT OR IGNORE INTO refs VALUES (?,?)", (target, value))
                if model == "workspace":
                    require(
                        pk == ws and row["name"] == record["workspace"]["name"], "Workspace differs"
                    )
                    scope += 1
                if "workspace_id" in row:
                    require(row["workspace_id"] == ws, "Mixed workspace records")
                if model == "audit" and pk == record["audit"]:
                    audit = (
                        row["action"] == "handback"
                        and row["target"] == ws
                        and row["changes"]["ticket"] == record["ticket"]
                    )
                for field in binary:
                    ref = row[field]
                    if ref is None:
                        require(columns[field]["nullable"], "Missing original")
                        continue
                    file = f"originals/{model}/{pk}/{field}.bin"
                    file_proof(z, ref, file)
                    expected.add(file)
                    counts["files"] += 1
                    counts["bytes"] += ref["bytes"]
                total += 1
        require(
            total == table["rows"] and proof.hexdigest() == table["sha256"],
            "Table checksum differs: " + model,
        )
        counts["rows"] += total
    require(scope == 1 and audit, "Invalid office or audit reference")
    require(counts == record["counts"], "Inventory totals differ")
    require(names == expected, "Unexpected ZIP contents")
    return record


def selected(z, name, pk):
    with z.open(f"records/{name}.jsonl") as stream:
        for row in stream:
            if pk is None or json.loads(row)["id"] == pk:
                yield row


def read(opts):
    with opts.archive.open("rb") as source:
        require(
            HEX.fullmatch(opts.sha256)
            and hashlib.file_digest(source, "sha256").hexdigest() == opts.sha256,
            "Archive checksum differs",
        )
        source.seek(0)
        with ZipFile(source) as z:
            report = verify(z)
            if not opts.table:
                require(
                    not (opts.output or opts.original or opts.id is not None),
                    "Choose --table first",
                )
                values = report["counts"]
                print(
                    f"Verified office {report['workspace']['id']}, {report['as_of']}, {values['rows']} records, {values['files']} files, {values['bytes']} bytes"
                )
                if opts.list:
                    for key, t in sorted(report["tables"].items()):
                        print(key, t["rows"], ",".join(t["fields"]))
                return
            require(opts.table in report["tables"], "Unknown table")
            rows = selected(z, opts.table, opts.id)
            if opts.original:
                require(
                    opts.id is not None and opts.output,
                    "Choose one record with --id and a new --output file",
                )
                definition = report["tables"][opts.table]["fields"].get(opts.original)
                require(
                    definition and definition["type"] == "BinaryField", "Unknown original field"
                )
                row = next(rows, None)
                require(row is not None, "Unknown record")
                ref = json.loads(row)[opts.original]
                require(ref is not None, "This record has no such original")
                with z.open(ref["path"]) as data, opts.output.open("xb") as result:
                    shutil.copyfileobj(data, result)
                return
            require(not opts.output, "--output requires --original")
            found = False
            for line in rows:
                sys.stdout.buffer.write(line)
                found = True
            require(found or opts.id is None, "Unknown record")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--sha256", required=True, help="Expected digest from a separate trusted record"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--table")
    mode.add_argument("--list", action="store_true")
    parser.add_argument("--id", type=int)
    parser.add_argument("--original", help="Binary field name")
    parser.add_argument("--output", type=Path)
    try:
        read(parser.parse_args())
    except (
        sqlite3.Error,
        OverflowError,
        BadZipFile,
        ValueError,
        KeyError,
        AttributeError,
        RuntimeError,
        TypeError,
        EOFError,
        OSError,
    ) as exc:
        raise SystemExit(f"Handback verification or reading failed: {exc}") from exc


if __name__ == "__main__":
    main()
