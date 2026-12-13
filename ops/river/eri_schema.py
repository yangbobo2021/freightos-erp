# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Pinned standalone CESNI schema definitions, verified before use."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django.conf import settings
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from ..cds.schemas import parse

VERSION = "1.4"
REVISIONS = {
    "erinot": "b94a584a3b16b82afd001df039111b45d71a6721",
    "erirsp": "4255a2070c2bfab6df78f5bb34cf0c6a215a2e59",
    "erivoy": "f3c81dd63108e409ed56856a84510d97d03565ab",
}
DIGESTS = {
    "erinot": "9255b2b581ff4490ccedd7bbd3c14222a679e5431d5784731fa5256b4351a59c",
    "erirsp": "141d65625ea68c11c9e228a6d8eef49577bf02214af91c661c1056d4b7d8dd82",
    "erivoy": "922ab64e20a1c97282c4a15c75f3133222b475ac04b85b8dcc85b093fe246dfa",
}


def folder():
    return Path(getattr(settings, "ERI_CATALOGUE", settings.LOCAL_DIR / "eri")) / VERSION


def source(key):
    return f"https://raw.githubusercontent.com/cesniti/{key}_xsd/{REVISIONS[key]}/{key.upper()}.xsd"


def namespace(key):
    return f"https://ris.cesni.eu/_assets/ERI-{key.upper()}/{VERSION}"


@lru_cache(maxsize=3)
def compile_one(key, raw):
    ensure(sha256(raw).hexdigest() == DIGESTS[key], f"ES-RIS {key.upper()} · 文件摘要不符。")
    return ET.XMLSchema(parse(raw))


def schema(key):
    try:
        raw = (folder() / (key + ".xsd")).read_bytes()
    except OSError as exc:
        raise ValidationError("请先用 eri_schemas --install 安装核定版 ES-RIS 文件。") from exc
    return compile_one(key, raw)


def validate(key, raw):
    root = parse(raw)
    ensure(
        root.tag == "{" + namespace(key) + "}" + key.upper()
        and root.get("VersionMajor") == "1"
        and root.get("VersionMinor") == "4",
        "请核对 ERI 报文种类、命名空间和版本。",
    )
    try:
        schema(key).assertValid(root)
    except ET.DocumentInvalid as exc:
        err = exc.error_log.last_error
        row = err.line if err is not None else 0
        raise ValidationError(
            f"请按 {key.upper()} {VERSION} 核对 XML 第 {row} 行附近的元素、顺序和取值。"
        ) from exc
    return root
