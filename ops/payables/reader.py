# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Local document reading, with explicit opt-in to a separate annotation step."""

from .. import vision
from ..files import MAX_TEXT
from . import extract


def parse(packet):
    if packet.filename.lower().endswith((".csv", ".xlsx")):
        return extract.table(packet.filename, bytes(packet.data), packet.kind == "credit")
    result = extract.text(packet.text, packet.kind == "credit")
    if not packet.text and packet.mime in vision.SUPPORTED:
        extract.warn(result, "scan")
    if len(packet.text) >= MAX_TEXT:
        extract.warn(result, "truncated")
    return result


def keep_scan(packet, result):
    if not packet.scanned:
        return
    if "scan" in packet.extracted:
        result["scan"] = packet.extracted["scan"]
    if "truncated" in packet.extracted.get("warnings", []):
        extract.warn(result, "truncated")


def read(packet, request, method, from_model):
    if method == "model":
        result = from_model(packet, request)
        keep_scan(packet, result)
        return packet.scanned, result
    if method == "vision":
        data = vision.recognize(packet, keys=())
        result = extract.text(data["text"], packet.kind == "credit")
        result["scan"] = vision.summary(data, positions=True)
        if data["truncated"]:
            extract.warn(result, "truncated")
        return data["text"], result
    return "", parse(packet)
