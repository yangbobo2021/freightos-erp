# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Evidence-backed versioning and carrier acceptance of rail documentation."""

import re
from collections import defaultdict

from django.utils import timezone

from ..access import record_event, revise
from ..boards.base import route
from ..boards.duties import request_action, resolve_action
from ..boards.freight import canonical_digest, ensure
from ..controls.registers import independent
from ..movement import REVIEWED
from ..planning import unseal
from . import common as c
from . import papers as p
from .models import RailAttachment, RailCoverage, RailNote


def verify_terms(profile, contents, fields, issue):
    ensure(issue <= timezone.localdate(), "请按已有制单记录登记日期。")
    if profile == "cn":
        ensure(
            fields["consignor_contact"]
            and fields["consignee_contact"]
            and fields["agent"]
            and fields["agent_contact"],
            "请补齐经办人和各方联系方式。",
        )
    if profile in p.CIM:
        ensure(fields["clause"], "请记录承运方确认的适用声明。")
        per_leg = defaultdict(set)
        for wagon in contents["wagons"]:
            per_leg[wagon["leg"]].add(wagon["identity"])
        ensure(
            all(len(group) <= 1 for group in per_leg.values()) or fields["group_authority"],
            "多车同单请另附承托双方的约定依据。",
        )
    if profile in p.SMGS:
        ensure(
            fields["border"]
            and fields["weight_method"]
            and fields["provider"]
            and fields["language"],
            "请记录过境站、定重依据、供车方与运单语言。",
        )
    if profile == "joint":
        ensure(
            fields["participants"] and fields["transition"],
            "请确认承运参与方、适用线路和转换方向。",
        )
    else:
        ensure(not fields.get("transition"), "仅共同运单适用转换方向。")
    if profile == "na":
        ensure(fields["routing"], "请提供承运与交接路由依据。")
    for k in (
        "consignor_address",
        "consignee_address",
        "carrier_address",
        "terms",
        "scope_authority",
        "place",
        "payment",
        "attachments_statement",
    ):
        ensure(fields[k], "请补齐运单条款。")
    if any(x["category"] in REVIEWED for x in contents["cargo"]):
        ensure(fields["special"], "请补充适用的专项复核与运输证明。")
    required = {x["part"] for x in contents["cargo"]}
    rows = fields.pop("codes")
    values = {}
    for row in rows:
        key = row["part"].pk
        ensure(key in required and key not in values, "编码须与所选运单货物一一对应。")
        if profile == "na":
            ensure(re.fullmatch(r"[0-9]{7}", row["code"]), "请按所选北美模板核对七位 STCC。")
        values[key] = row["code"]
    ensure(profile not in p.SMGS | {"na"} or set(values) == required, "请补齐逐项铁路货物编码。")
    if fields.get("contracted"):
        fields["contracted"] = fields["contracted"].isoformat()
    fields["codes"] = {str(k): v for k, v in values.items()}


def attachment_list(r, selection):
    result = []
    for entry in selection:
        doc = entry["document"]
        if doc:
            ensure(
                doc.shipment_id == r.shipment_id and doc.reviewed_by_id and not doc.archived_reason,
                "仅限本票已核对文件。",
            )
        result.append(
            dict(
                label=entry["label"],
                reference=entry["reference"],
                held_by=entry["held_by"],
                document=doc.number if doc else "",
                checksum=doc.checksum if doc else "",
            )
        )
    return result


def unique_digest(n):
    return canonical_digest(
        n.reference,
        n.edition,
        n.medium,
        n.profile,
        str(n.issued),
        str(n.takeover),
        n.terms,
        n.facts,
        n.evidence,
    )


def prepare(board, r, d, profile):
    proposal = unseal(board, r, p.PURPOSE, d["snapshot"])
    scope = proposal["scope"]
    ensure(scope["profile"] == profile, "所选运单约定已变。")
    result, _, source = p.base_evidence(r, scope)
    ensure(
        canonical_digest(result.facts, source) == proposal["digest"],
        "配载或历史参照已变，请重新制单。",
    )
    fields = {
        k: v
        for k, v in d.items()
        if k
        not in ("reference", "snapshot", "medium", "issued", "takeover", "attachments", "evidence")
    }
    verify_terms(scope["profile"], result.facts, fields, d["issued"])
    files = attachment_list(r, d["attachments"])
    fields["attachments"] = files
    old = result.old
    n = board.add(
        RailNote,
        "RN",
        plan=result.plan,
        issuer=r.operator,
        predecessor=result.prior,
        replaces=old,
        edition=(old.edition + 1 if old else 1),
        profile=scope["profile"],
        boundary=result.boundary,
        first=result.facts["first"],
        last=result.facts["last"],
        reference=d["reference"],
        medium=d["medium"],
        issued=d["issued"],
        takeover=d["takeover"],
        terms=fields,
        facts=result.facts,
        proposal=source,
        digest="",
        evidence=d["evidence"],
        author=board.req.member,
    )
    n.digest = unique_digest(n)
    n.save(update_fields=["digest"])
    RailCoverage.objects.bulk_create(
        [RailCoverage(workspace=board.ws, note=n, load=x) for x in result.loads]
    )
    for item, original in zip(files, d["attachments"], strict=True):
        board.add(RailAttachment, note=n, **original, checksum=item["checksum"])
    record_event(
        board.req, n, "prepare", reference=n.reference, edition=n.edition, summary=n.digest
    )
    request_action(
        board.req,
        route(c.NOTES, n.pk),
        "rail-note",
        n.number + " · 复核运单与适用范围",
        shipment=r.shipment,
        urgent=False,
    )
    return c.NOTES, n


def fresh(n):
    basis = p.cover(n.plan.order, n.facts["scope"], n)
    ensure(
        unique_digest(n) == n.digest and basis.facts == n.facts, "运单或关联资料已变，请重新核实。"
    )
    if n.predecessor_id:
        ensure(n.predecessor.state == "accepted", "前单已失效。")
    for x in (
        n.attachments.filter(document__isnull=False)
        .select_related("document")
        .defer("document__data", "document__text")
    ):
        ensure(
            x.document.reviewed_by_id
            and not x.document.archived_reason
            and x.document.checksum == x.checksum,
            "运单随附材料发生变化。",
        )


def checkpoint(n):
    return route(c.NOTES, n.pk)


def review(board, n, d):
    independent(board, n)
    ok = d["decision"] == "accept"
    if ok:
        fresh(n)
        request_action(
            board.req,
            checkpoint(n),
            "rail-original",
            n.number + " · 核实运单签认及正本",
            shipment=n.plan.order.shipment,
            urgent=False,
        )
    else:
        n.coverage.update(active=False)
    revise(
        n, reviewer=board.req.member, decision=d["evidence"], state="verified" if ok else "rejected"
    )
    resolve_action(board.req, checkpoint(n), "rail-note", n.decision)
    revise(n.plan.order)


def accept(board, n, d, returned=None):
    from ..railnet.handoff import gate
    from ..railnet.instructions import conclusion

    fresh(n)
    conclusion(n, d["at"], True)
    gate(n, returned)
    since = n.plan.order.confirmed_at
    if n.predecessor_id:
        since = max(since, n.predecessor.accepted_at)
    c.chronological(d["at"], since)
    ensure(
        c.local(
            n.coverage.select_related("load__hop__first__station")
            .order_by("load__hop__seq")
            .first()
            .load.hop.first.station,
            d["at"],
        ).date()
        >= n.issued,
        "签认日期早于制单。",
    )
    revise(
        n,
        actor=board.req.member,
        accepted_at=d["at"],
        receipt=d["reference"],
        counterparty=d["counterparty"],
        signature=d["signature"],
        original=d["original"],
        authority=d["evidence"],
        state="accepted",
    )
    revise(n.plan.order)
    resolve_action(board.req, checkpoint(n), "rail-original", n.authority)


def revoke(board, n, d):
    from ..railnet import ecn_flow, handoff
    from ..railnet.instructions import conclusion

    conclusion(n, d["at"], False)
    ecn_flow.revoke(board, n, d["at"])
    handoff.revoke(board, n, d)
    ensure(not n.reconsigned.filter(state__in=p.LIVE).exists(), "请先处理重办的后程运单。")
    ensure(
        not n.coverage.filter(active=True).exclude(load__state="planned").exists(),
        "该版运单已用于现场交接。",
    )
    c.chronological(d["at"], n.accepted_at)
    n.coverage.update(active=False)
    revise(
        n,
        state="void",
        reason=d["evidence"],
        withdrawal=dict(d, at=d["at"].isoformat(), actor=board.req.member.user.username),
    )
    revise(n.plan.order)
    for key in ("rail-note", "rail-original"):
        resolve_action(board.req, checkpoint(n), key, n.reason)


def protect(doc):
    from ..railnet import handoff

    handoff.protect(doc)
    ensure(
        not doc.rail_attachments.filter(note__state__in=p.LIVE).exists(),
        "文件已随铁路运单使用，须先按原凭据处理更正。",
    )
