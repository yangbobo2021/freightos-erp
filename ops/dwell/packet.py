# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Single-charge AP originals come from the existing finance inbox."""

from decimal import Decimal

from django.db.models import Exists, OuterRef

from ..access import Conflict
from ..billing.identity import key
from ..boards.forms import Lookup
from ..boards.freight import ensure
from ..payables.models import SupplierLink, SupplierPacket
from .models import PortInvoice
from .reading import HEADERS, enrich


def available(q, req, assessment):
    other = (
        PortInvoice.objects.filter(workspace=req.workspace, packet=OuterRef("pk"))
        .exclude(calculation__assessment=assessment)
        .exclude(calculation__assessment__state="void")
    )
    billed = SupplierLink.objects.filter(workspace=req.workspace, source_id=OuterRef("pk")).exclude(
        bill__state="cancelled"
    )
    return (
        q.filter(kind="invoice", archived_reason="")
        .filter(~Exists(other), ~Exists(billed))
        .defer("data", "scanned", "text")
    )


ORIGINALS = Lookup(
    SupplierPacket,
    ("number", "filename", "extracted__reference", "extracted__vendor"),
    lambda p: f"{p.number} · {p.extracted.get('reference', '')} · {p.filename}",
    available,
)


def readings(p, flow, legacy=False):
    doc = p.extracted
    ensure(
        len(doc.get("lines", ())) <= 1, "多项供应商原件请回到应付匹配，本入口只读取一项用箱费用。"
    )
    result = dict(
        number=p.number,
        version=p.version,
        method=p.method,
        checksum=p.checksum,
        values={k: doc[v] for v, k in HEADERS.items() if doc.get(v)},
        warnings=list(doc.get("warnings", [])),
    )
    if legacy:
        return result
    return enrich(result, p.scanned or p.text, flow)


def same_values(guess, data):
    for k, raw in guess.items():
        if k == "bands":
            if len(data[k]) != len(raw):
                return False
            for a, b in zip(data[k], raw, strict=True):
                if (
                    str(a["first"]) != b["first"]
                    or str(a["last"] or a["first"]) != b["last"]
                    or a["rate"] != Decimal(b["rate"])
                ):
                    return False
            continue
        if k == "net":
            try:
                if Decimal(raw) == data[k]:
                    continue
            except (ArithmeticError, TypeError, ValueError):
                pass
        if data[k] is None or key(str(data[k])) != key(str(raw)):
            return False
    return True


def original(req, a, d, legacy=False):
    packet = d.get("packet")
    version = d.get("source_version")
    if not packet and not version:
        return None, {}
    if not packet or not version or a.side != "AP":
        raise Conflict("请重新选择应付原件。")
    p = ORIGINALS.query(req, a).filter(pk=packet, version=version).first()
    if p is None:
        raise Conflict("应付原件已变化或已用于其他业务，请重新读取。")
    result = readings(p, a.tariff.flow, legacy)
    if not same_values(result["values"], d) or result["warnings"]:
        ensure(d["changed"], "请记录更正识别值或核实原件提示的依据。")
    return p, result
