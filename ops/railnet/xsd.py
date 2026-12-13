# SPDX-FileCopyrightText: 2026 yangbobo2021
"""ERA TD105 catalogue and Appendix E, verified locally before compilation."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django.conf import settings
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from ..cds.schemas import parse, parser

REVISION = "2daa71cfb37b87ee16b5e85352a365fde9a3dc91"
BASE = (
    "https://gitlab.com/era-europa-eu/public/era-telematics-tsi/tsi_telematics/-/raw/"
    + REVISION
    + "/TD_105_xsd/"
)
ACK = "Appendix_E.xsd"
MAIN = "taf_cat_complete.xsd"
HASHES = {
    ACK: "4f7de00d6943b75f144b85b19dc41d44a76532b749df23025b9d6fbd60e1829e",
    "TAP_TSI_codelist.xsd": "6c1091521b834da8c78092152bdec459a6eb068abd0e664d059098fca827c741",
    "taf_cat_codelists.xsd": "2fbc040627eab2ece454c46e82b778814d6cb74179d60978972bd9711228c09e",
    MAIN: "31518feda4371288bb1d370aab42ce144f8668cdaa07c5447d9c65cf77816dc1",
}
NS = "http://www.era.europa.eu/schemes/TAFTSI/4.0"
VERSION = "4.0.0"


def folder():
    return Path(getattr(settings, "RAIL_TEL_CATALOGUE", settings.LOCAL_DIR / "rail-tel")) / VERSION


def verify(files):
    for key, digest in HASHES.items():
        ensure(
            key in files and sha256(files[key]).hexdigest() == digest,
            "ERA TD105 · " + key + " 摘要不符。",
        )


def load():
    try:
        files = {k: (folder() / k).read_bytes() for k in HASHES}
    except OSError as exc:
        raise ValidationError("请先用 rail_schemas --install 安装核定版 ERA TD105。") from exc
    verify(files)
    return files


class Assets(ET.Resolver):
    def __init__(self, files):
        self.files = files

    def resolve(self, url, public_id, context):
        name = url.rsplit("/", 1)[-1]
        if name not in self.files:
            raise OSError("Outside reviewed catalogue")
        return self.resolve_string(self.files[name], context, base_url="file:///td105/" + name)


@lru_cache(maxsize=1)
def compile_pair(items):
    files = dict(items)
    verify(files)
    reader = parser()
    reader.resolvers.add(Assets(files))

    def library(key):
        return ET.XMLSchema(
            ET.fromstring(files[key], parser=reader, base_url="file:///td105/" + key)
        )

    return library(MAIN), library(ACK)


def schemas():
    return compile_pair(tuple(load().items()))


def inspect(raw):
    obj = parse(raw)
    ci = obj.tag == "LI_TechnicalAck"
    ensure(ci or ET.QName(obj).namespace == NS, "报文根或版本命名空间不符。")
    try:
        schemas()[int(ci)].assertValid(obj)
    except ET.DocumentInvalid as exc:
        line = exc.error_log.last_error.line if exc.error_log.last_error is not None else 0
        raise ValidationError(
            f"请按 TD105 {VERSION} 核对 XML 第 {line} 行附近的元素、顺序及取值。"
        ) from exc
    return obj
