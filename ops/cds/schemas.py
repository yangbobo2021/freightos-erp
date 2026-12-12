# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Use only the selected edition of the government XML schema, resolved locally."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django.conf import settings
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from .releases import PATHS


def directory():
    return Path(getattr(settings, "CDS_SCHEMAS", settings.LOCAL_DIR / "cds"))


def parser():
    return ET.XMLParser(
        resolve_entities=False,
        load_dtd=False,
        no_network=True,
        huge_tree=False,
        remove_comments=True,
        remove_pis=True,
    )


def parse(raw):
    if isinstance(raw, str):
        raw = raw.encode()
    ensure(raw and len(raw) <= 4_000_000, "报文须为 4 MB 内的 UTF-8 XML。")
    try:
        raw.decode("utf-8-sig")
        root = ET.fromstring(raw, parser=parser())
        info = root.getroottree().docinfo
        ensure(
            not info.doctype and info.encoding.lower().replace("-", "") == "utf8",
            "仅支持不含 DTD 的 UTF-8 XML。",
        )
        return root
    except (UnicodeError, ValueError, ET.XMLSyntaxError) as exc:
        raise ValidationError("请核查 XML 编码及结构。") from exc


META = "urn:wco:datamodel:WCO:DocumentMetaData-DMS:2"
DEC = "urn:wco:datamodel:WCO:DEC-DMS:2"
RES = "urn:wco:datamodel:WCO:RES-DMS:2"


def check_files(folder, version):
    ensure(version in PATHS, "请选择支持的接口版本。")
    for name, expected in PATHS[version].items():
        path = folder / version / "schemas" / name
        try:
            ensure(
                sha256(path.read_bytes()).hexdigest() == expected,
                f"{version} · {name} 模式摘要不一致。",
            )
        except OSError as exc:
            raise ValidationError("尚未载入此版 CDS 官方模式，请先配置。") from exc


@lru_cache(maxsize=8)
def compile_schema(directory, version, notification):
    check_files(directory, version)
    base = directory / version / "schemas"
    try:
        if notification:
            wrapper = ET.fromstring(
                f"""<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="{META}" elementFormDefault="qualified">
              <xs:include schemaLocation="wco/notification/DocumentMetaData_2_DMS.xsd"/>
              <xs:import namespace="{RES}" schemaLocation="wco/notification/WCO_RES_2_DMS.xsd"/>
            </xs:schema>""".encode(),
                parser=parser(),
                base_url=(base.resolve() / "notification.xsd").as_uri(),
            )
            return ET.XMLSchema(wrapper)
        return ET.XMLSchema(ET.parse(str(base / "customs" / "wrapper_submit.xsd"), parser()))
    except (OSError, ET.LxmlError) as exc:
        raise ValidationError("无法读取所选 CDS 模式。") from exc


def schema(version, notification=False):
    return compile_schema(directory(), version, notification)


def validate(tree, version, notification=False):
    xsd = schema(version, notification)
    try:
        xsd.assertValid(tree)
    except ET.DocumentInvalid as error:
        details = [f"L{x.line} · {x.message[:240]}" for x in list(error.error_log)[:8]]
        raise ValidationError(details or ["请核对 CDS 报文结构。"]) from error


def nodes(node, path):
    return node.findall("/".join("{*}" + tag for tag in path.split("/")))


def child(node, path, required=True):
    result = nodes(node, path)
    ensure(len(result) == 1 or (not required and not result), path + " · 请核实节点数。")
    return result[0] if result else None


def read(node, path, required=True):
    elem = child(node, path, required)
    out = (elem.text or "").strip() if elem is not None else ""
    ensure(not required or out, path + " · 缺少信息。")
    return out
