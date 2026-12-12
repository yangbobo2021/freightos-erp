# SPDX-FileCopyrightText: 2026 yangbobo2021
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from django.conf import settings
from lxml import etree as ET
from rest_framework.exceptions import ValidationError

from ..boards.freight import ensure
from ..cds.schemas import parse

REVISION = "c0087ec512524cc7306e4a09620e57248fa21a58"
DIGEST = "8dc264323e8f72380132684ece122a15833e726fa9322d662f776742d055512f"
NAME = "ALL_CTC_XSDs_v60.4.16.zip"
VERSION = "60.4.16"
URL = f"https://raw.githubusercontent.com/hmrc/transit-movements-validator/{REVISION}/conf/v3_0/xsd/{NAME}"
NS = "http://ncts.dgtaxud.ec"


def file():
    return Path(getattr(settings, "NCTS_SCHEMAS", settings.LOCAL_DIR / "ncts")) / NAME


def data():
    path = file()
    try:
        raw = path.read_bytes()
    except OSError as ex:
        raise ValidationError("请先运行 ncts_schemas --install 安装核定的过境报文规范。") from ex
    ensure(sha256(raw).hexdigest() == DIGEST, "请重装已核定版本的过境规范。")
    return raw


@lru_cache(maxsize=1)
def assets(raw):
    ensure(sha256(raw).hexdigest() == DIGEST, "过境规范版本不符。")
    with ZipFile(BytesIO(raw)) as source:
        return {k: source.read(k) for k in source.namelist() if "/" not in k and k.endswith(".xsd")}


class Library(ET.Resolver):
    def __init__(self, files):
        super().__init__()
        self.files = files

    def resolve(self, url, public_id, context):
        name = url.split("/")[-1]
        if name not in self.files:
            raise OSError("Not in the reviewed CTC package")
        return self.resolve_string(self.files[name], context, base_url="file:///ctc/" + name)


@lru_cache(maxsize=40)
def compiled(raw, kind):
    files = assets(raw)
    key = kind.lower() + ".xsd"
    ensure(key in files and key.startswith("cc"), "无法识别过境消息类型。")
    reader = ET.XMLParser(load_dtd=False, no_network=True, resolve_entities=False)
    reader.resolvers.add(Library(files))
    doc = ET.fromstring(files[key], parser=reader, base_url="file:///ctc/" + key)
    return ET.XMLSchema(doc)


def verify(raw):
    f = assets(raw)
    for key in sorted(f):
        if key.startswith("cc"):
            compiled(raw, key[:6])
    return len(f)


def validate(root, kind):
    schema = compiled(data(), kind)
    try:
        schema.assertValid(root)
    except ET.DocumentInvalid as exc:
        # Never echo confidential values from the source in validation responses.
        row = exc.error_log.last_error.line if exc.error_log.last_error is not None else 0
        raise ValidationError(
            f"{kind} · 请按 NCTS {VERSION} 核对第 {row} 行附近的字段、取值与次序。"
        ) from exc


def inspect(raw):
    node = parse(raw)
    kind = ET.QName(node).localname
    ensure(
        node.tag == f"{{{NS}}}" + kind and node.get("PhaseID", "NCTS6") == "NCTS6",
        "请核对 NCTS 第六阶段根节点和命名空间。",
    )
    ensure(
        all("accesscode" not in ET.QName(v).localname.casefold() for v in node.iter()),
        "禁止导入含担保访问码的消息。",
    )
    ensure(node.findtext("messageType") == kind, "报文类型与根节点不符。")
    validate(node, kind)
    return node
