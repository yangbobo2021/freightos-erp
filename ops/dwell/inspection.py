# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Versioned, read-before-write comparison for charges under a selected US billing regime."""

import json

from django.core.serializers.json import DjangoJSONEncoder

from ..access import FINANCE, Conflict, revise
from ..billing.identity import check_reference
from ..boards.base import Board, command, group, option, suggestions
from ..boards.forms import area, count, proof, ref, text, validate
from ..boards.freight import canonical_digest, ensure
from . import findings, observed, packet, portbill
from .engine import snapshot, today
from .models import PortInvoice


def latest(a):
    return a.calculations.get(revision=a.revision)


def verify(a, c):
    if snapshot(a) != c.snapshot:
        raise Conflict("实际节点、日历、费率或分摊资料已变化，请退回重算。")


def required(a):
    return a.state == "approved" and a.regime != "contract" and bool(latest(a).net)


def available(a):
    if a.state != "approved":
        return False
    if not required(a):
        return True
    record = latest(a).inspections.first()
    return bool(record and not record.held)


def data_inputs(a):
    fields = observed.inputs(a)
    if a.side == "AP":
        fields = [
            count("packet", "应付原件|AP original", 1, 2**63 - 1, required=False, readonly=True),
            count("source_version", "识别版本|Reading version", required=False, readonly=True),
            *fields,
            area("changed", observed.TITLES["changed"], 300),
        ]
    return fields


def compare(req, a, c, d, legacy=False):
    verify(a, c)
    p, reading = packet.original(req, a, d, legacy)
    result = portbill.inspect(
        c.snapshot,
        d,
        today(a),
        vendor=a.party.name,
        authority=a.tariff.start_event in ("available", "earliest"),
    )
    document = json.loads(json.dumps(d, cls=DjangoJSONEncoder))
    return p, reading, result, document


def fingerprint(c, actor, edition, document, reading):
    return canonical_digest(
        c.workspace_id, c.assessment_id, c.revision, c.snapshot, actor, edition, document, reading
    )


def unchanged(prior, document, reading):
    # Claiming an original bumps its lock version even if no observed values changed.
    return prior.document | {"source_version": None} == document | {
        "source_version": None
    } and prior.readings | {"version": None} == reading | {"version": None}


def capture(board, a, d):
    c = latest(a)
    p, reading, result, document = compare(board.req, a, c, d)
    prior = c.inspections.first()
    ensure(
        not prior or not unchanged(prior, document, reading),
        "原票及核对依据与上版相同，请直接核查现有记录。",
    )
    edition = prior.edition + 1 if prior else 1
    item = board.add(
        PortInvoice,
        calculation=c,
        edition=edition,
        actor=board.req.member,
        packet=p,
        received=d["received"],
        invoice=d["invoice"],
        document=document,
        readings=reading,
        checks=result.checks,
        issue_by=result.issue_by,
        file_by=result.file_by,
        held=result.held,
        signature=fingerprint(c, board.req.member.pk, edition, document, reading),
    )
    if p:
        # Invalidate open matching forms when the original is taken into the fee workflow.
        revise(p)
    return item


def release(board, a, c, d):
    item = c.inspections.select_related("actor__user").first()
    if not item or item.held or item.signature != d["inspection"]:
        raise Conflict("请重新读取最新原票，完成差异核对后再登记。")
    ensure(item.actor_id != board.req.member.pk, "请由另一名财务人员核实原件并登记。")
    if item.signature != fingerprint(c, item.actor_id, item.edition, item.document, item.readings):
        raise Conflict("原票核对依据已变更，请重新核实。")
    clean = validate(data_inputs(a), board.req, a, item.document)
    if item.packet_id:
        current = packet.ORIGINALS.query(board.req, a).filter(pk=item.packet_id).first()
        if not current or current.version != item.readings["version"] + 1:
            raise Conflict("应付原件已变化或已用于其他业务，请重新读取。")
        clean["source_version"] = current.version
    _, reading, result, _ = compare(board.req, a, c, clean, legacy=not item.readings.get("format"))
    if item.packet_id:
        reading["version"] = item.readings["version"]
    if (
        result.held
        or result.issue_by != item.issue_by
        or result.file_by != item.file_by
        or reading != item.readings
    ):
        raise Conflict("请重新读取最新原票，完成差异核对后再登记。")
    check_reference(board.ws, a.side, a.party.name, item.invoice, manual=not item.packet_id)
    fields = {
        k: v
        for k, v in item.document.items()
        if k in observed.FMC_FIELDS and v is not None and v != ""
    }
    details = dict(
        fields,
        invoice=item.invoice,
        issued=item.document["issued"],
        due=item.document["due"],
        received=str(item.received),
        inspection=item.edition,
        signature=item.signature,
        inspected_by=item.actor.user.username,
        original_evidence=item.document["evidence"],
        issue_by=str(item.issue_by),
        dispute_by=str(item.file_by),
        evidence=d["evidence"],
    )
    return details


def post_fields(c):
    row = c.inspections.first()
    return [
        text("inspection", "核对版本|Inspection", 64, readonly=True, default=row.signature),
        proof("独立复核及登记凭证|Independent review and posting evidence"),
    ]


class Inspections(Board):
    @command(
        "read-invoice",
        "从应付原件核对|Read AP original",
        [ref("packet", "本机构单项账单|Single-charge invoice", packet.ORIGINALS)],
        roles=FINANCE,
        when=lambda a: a.side == "AP" and required(a),
        preview=True,
        style="ai",
        help="使用供应商账单中已有的识别结果，原件应仅涉及本项费用。|Use an existing supplier reading for this charge only.",
    )
    def read_invoice(self, a, d):
        p = d["packet"]
        src = packet.readings(p, a.tariff.flow)
        values = dict(src["values"], packet=p.pk, source_version=p.version)
        evidence = group(
            "识别候选值|Extracted candidates",
            [
                ("凭据|Source", p.number),
                ("文件名|File", p.filename),
                *[(observed.TITLES[k], v) for k, v in src["values"].items() if k != "bands"],
                ("已读收费区间|Periods read", len(values.get("bands", []))),
                ("待核提示数|Warnings", len(src["warnings"])),
            ],
        )
        return suggestions(
            "inspect",
            [
                option(
                    "按原件逐项核对|Verify the original",
                    "核对后才能保存，发现金额或日期差异时请保留票面实值。|Retain observed differences in the amount and dates.",
                    values,
                    [evidence, *findings.locate(src)],
                )
            ],
            "未填字段请对照原件，不会从核定值补齐。|Complete the remaining fields from the invoice. Approved amounts are not copied.",
        )

    def inspect_fields(self, a):
        return data_inputs(a)

    @command(
        "inspect",
        "登记原票核对|Inspect invoice",
        "inspect_fields",
        roles=FINANCE,
        when=required,
        style="primary",
        help="逐项填写这张原票。缺项请留空，差异将暂缓入账。每次保存留存独立版本。|Copy the invoice as received. Leave absent items blank. Each save keeps one edition and discrepancies hold posting.",
    )
    def inspect(self, a, d):
        capture(self, a, d)

    @command(
        "copy-invoice",
        "从上次核对更正|Revise last check",
        roles=FINANCE,
        when=lambda a: required(a) and latest(a).inspections.exists(),
        preview=True,
    )
    def copy_invoice(self, a, d):
        prior = latest(a).inspections.first()
        values = dict(prior.document, evidence="")
        if prior.packet_id:
            values.update(source_version=prior.packet.version, changed="")
        return suggestions(
            "inspect",
            [
                option(
                    "核实更正内容|Verify changes",
                    "沿用上版原票字段，收到新原件请改从新原件核对。|Recheck the same original. Choose a new document when replacing it.",
                    values,
                    findings.locate(prior.readings),
                )
            ],
        )
