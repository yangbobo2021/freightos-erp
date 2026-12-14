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
HEADERS = {
    "invoice": "reference",
    "issued": "issue_on",
    "due": "due_on",
    "currency": "currency",
    "net": "total",
    "party": "vendor",
}


def readings(p):
    doc = p.extracted
    ensure(
        len(doc.get("lines", ())) <= 1, "多项供应商原件请回到应付匹配，本入口只读取一项用箱费用。"
    )
    return dict(
        number=p.number,
        version=p.version,
        method=p.method,
        checksum=p.checksum,
        values={k: doc[v] for k, v in HEADERS.items() if doc.get(v)},
        warnings=doc.get("warnings", []),
    )


def same_values(guess, data):
    for k, raw in guess.items():
        if k == "net":
            try:
                if Decimal(raw) == data[k]:
                    continue
            except (ArithmeticError, TypeError, ValueError):
                pass
        if data[k] is None or key(str(data[k])) != key(str(raw)):
            return False
    return True


def original(req, a, d):
    packet = d.get("packet")
    version = d.get("source_version")
    if not packet and not version:
        return None, {}
    if not packet or not version or a.side != "AP":
        raise Conflict("请重新选择应付原件。")
    p = ORIGINALS.query(req, a).filter(pk=packet, version=version).first()
    if p is None:
        raise Conflict("应付原件已变化或已用于其他业务，请重新读取。")
    result = readings(p)
    if not same_values(result["values"], d) or result["warnings"]:
        ensure(d["changed"], "请记录更正识别值或核实原件提示的依据。")
    return p, result
