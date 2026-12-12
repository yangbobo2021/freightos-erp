# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Validate supplied GS1 keys without allocating a company prefix or issuing a code."""

from ..boards.freight import ensure


def identifier(value, length, kind):
    ensure(
        len(value) == length and value.isascii() and value.isdecimal(),
        f"{kind} 需要 {length} 位数字。",
    )
    total = sum(int(n) * (3 if i % 2 == 0 else 1) for i, n in enumerate(value[-2::-1]))
    ensure((-total) % 10 == int(value[-1]), f"{kind} 校验位不符。")
    return value


def check_plate(plate):
    if plate.startswith("(00)"):
        identifier(plate[4:], 18, "SSCC")


# A strict input subset. Refuse unknown elements instead of guessing field lengths.
AI_LENGTH = {"00": 18, "01": 14, "10": 0, "11": 6, "17": 6, "21": 0}
PREFIXES = ("]C1", "]d2", "]Q3")
GS = "\x1d"


def elements(raw):
    import re

    result = {}
    human = raw.startswith("(")
    data = raw if human or not raw.startswith(PREFIXES) else raw[3:]
    while data:
        if human:
            match = re.match(r"\(([0-9]{2})\)", data)
            ensure(match, "请核对 GS1 括号字段。")
            key = match.group(1)
            data = data[match.end() :]
            stop = re.search(r"\([0-9]{2,4}\)", data)
            end = stop.start() if stop else len(data)
        else:
            key, data = data[:2], data[2:]
            end = AI_LENGTH.get(key) or (data.index(GS) if GS in data else len(data))
        ensure(
            key in AI_LENGTH and key not in result, "仅接受不重复的 00、01、10、11、17、21 字段。"
        )
        value, data = data[:end], data[end:]
        ensure(value and value.isascii() and value.isprintable(), "扫描字段为空或含不支持的字符。")
        size = AI_LENGTH[key]
        if size:
            ensure(len(value) == size and value.isdigit(), f"请核对 GS1 ({key}) 长度与数字。")
        else:
            ensure(len(value) <= 20, "批号或序列号超长。")
        if key in ("00", "01"):
            identifier(value, size, "SSCC" if key == "00" else "GTIN")
        result[key] = value
        if data.startswith(GS):
            data = data[1:]
    return result


def verify_item(product, scan, details, *, plate="", strict=False):
    if not scan.startswith((*PREFIXES, "(")):
        options = (product.sku, product.barcode)
        if strict and details.get("serial"):
            options = (details["serial"],)
        ensure(scan and scan in options, "请核对实扫货号、条码或序列号。")
        return
    data = elements(scan)
    ensure(
        "01" in data
        and product.barcode
        and len(product.barcode) in (8, 12, 13, 14)
        and data["01"] == product.barcode.zfill(14),
        "GTIN 与所选商品不一致。",
    )
    for key, field in (("10", "batch"), ("21", "serial"), ("11", "manufactured"), ("17", "expiry")):
        expected = details.get(field)
        if key in ("11", "17") and expected:
            expected = expected.strftime("%y%m%d")
        if key in data:
            ensure(data[key] == expected, f"条码中 ({key}) 与批次资料不一致。")
    if strict and details.get("serial"):
        ensure("21" in data, "请扫描含序列号的标签。")
    if "00" in data:
        ensure(plate == "(00)" + data["00"], "容器标签与扫描数据不符。")


def scan_stock(pos, value):
    if value == pos.number:
        return
    lot = pos.lot
    verify_item(
        lot.product,
        value,
        dict(batch=lot.batch, serial=lot.serial, manufactured=lot.manufactured, expiry=lot.expiry),
        plate=pos.plate,
        strict=True,
    )


def scan_plate(value, plate):
    if value.startswith(PREFIXES):
        raw = elements(value)
        ensure("00" in raw, "请核对容器 SSCC。")
        value = "(00)" + raw["00"]
    ensure(plate and value == plate, "请核对容器或托盘码。")
