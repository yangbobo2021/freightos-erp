# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Opt-in local validation against Part B of the July 2019 CIT/OSJD recommendation."""

import re
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django.conf import settings
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from ..cds.schemas import parse

EDITION = "1.4"
SOURCE = "https://cit-rail.org/media/files/documentation/freight/cim/e-fb_cim-smgs_en_2019-07-01.pdf?cid=285129"
PDF_SUM = "f7ac0072638ddb95f924feec606d90ff884efdff41c00fb1b4fe90b1c6d3ce4f"
XSD_SUM = "d08c9ac6343d1aef8d20a31d800670a241bf34cdcc19b365fe6f9329da641dab"
ROOT = "CIM_SMGS_ECNMessages"
GLOBAL = (ROOT, "Good", "LoadingTackles", "ReferenceNumbers", "Seals", "Ship", "UTI")
XML_SCHEMA = "http://www.w3.org/2001/XMLSchema"


def location():
    return (
        Path(getattr(settings, "RAIL_ECN_CATALOGUE", settings.LOCAL_DIR / "rail-ecn"))
        / EDITION
        / "CIM_SMGS_ECN_1.4.xsd"
    )


def component(block):
    # The printed source repeats each descendant as a separate example.
    # Take the entire first definition and retain only schema constraints.
    block = re.sub(r"<xs:annotation>.*?</xs:annotation>", "", block, flags=re.S)
    depth = 0
    for token in re.finditer(r"<(/?)xs:[^>]*?>", block):
        if not token[0].endswith("/>"):
            depth += -1 if token[1] else 1
        if depth == 0:
            raw = block[: token.end()]
            # Join wrapped numeric ranges and the two wrapped unit names.
            raw = re.sub(r"-\s*\n\s*", "-", raw)
            raw = re.sub(r"(square|cubic) +\n *meter", r"\1 meter", raw)
            return parse('<part xmlns:xs="' + XML_SCHEMA + '">' + raw + "</part>")[0]
    raise ValidationError("ECN 1.4 定义不完整。")


def from_book(book):
    content = re.sub(
        r"Specifications for the electronic CIM/SMGS consignment note \d+\s*\n", "", book
    )
    schema = ET.Element(
        ET.QName(XML_SCHEMA, "schema"),
        nsmap={"xs": XML_SCHEMA},
        elementFormDefault="qualified",
        attributeFormDefault="unqualified",
    )
    used = set()
    for m in re.finditer(
        r'^source\s+(<xs:(element|simpleType|complexType)\s+name="([^"]+)")', content, re.M
    ):
        name = m[3]
        if (m[2] == "element" and name not in GLOBAL) or name in used:
            continue
        used.add(name)
        schema.append(component(content[m.start(1) :].split("\nsource ", 1)[0]))
    for node in schema.iter():
        ensure(
            not (node.text or "").strip() and not (node.tail or "").strip(),
            "ECN 结构中有意外文本。",
        )
        node.text = None
        node.tail = None
    data = ET.tostring(schema, method="c14n")
    compile_schema(data)
    return data


def extract(pdf):
    import io

    from pypdf import PdfReader

    ensure(sha256(pdf).hexdigest() == PDF_SUM, "请提供核准版本的 CIT 2019 英文 PDF。")
    reader = PdfReader(io.BytesIO(pdf))
    # Part B, first top-level definition and the remaining global definitions.
    pages = [*range(32, 104), *range(541, 649)]
    return from_book("\n".join(reader.pages[i].extract_text() for i in pages))


@lru_cache(maxsize=1)
def compile_schema(data):
    ensure(sha256(data).hexdigest() == XSD_SUM, "ECN 1.4 校验文件摘要不符，请重新安装。")
    return ET.XMLSchema(parse(data))


def catalogue():
    try:
        return compile_schema(location().read_bytes())
    except OSError as exc:
        raise ValidationError("请先运行 ecn_schemas 安装核准的 ECN 1.4 校验文件。") from exc


def inspect(raw):
    root = parse(raw)
    ensure(root.tag == ROOT, "请使用 ECN 1.4 共同运单。")
    schema = catalogue()
    try:
        schema.assertValid(root)
    except ET.DocumentInvalid as exc:
        error = exc.error_log.last_error
        number = error.line if error is not None else 0
        message = f"ECN 1.4 XML 第 {number} 行附近的类型、字段或顺序不符。"
        if root.find(".//UTI") is not None:
            message += "请另核伙伴采用的装载单元编号约定及校验版本。"
        raise ValidationError(message) from exc
    return root
