# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A bounded decision engine. Alternatives carry evidence, effects and non-negotiable gates."""

import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer

from ..access import DESK, SALES, STAFF, require
from ..assistant import job_answer, job_context, notice_facts, workspace_job
from ..contracts import space
from ..contracts.calendar import Route
from ..models import Quote, Rate, Shipment, Stage, Task
from ..money import unit_text
from ..movement import LANE_FIELDS, UNITS, Basis, next_step, stage_words
from ..pricing import breakdown, candidate_values, totals
from ..sales.offers import replacement_candidate
from .basis import observe
from .clarify import questions
from .intake import extract_intake, resolve_subject, source_digest
from .scoring import rank, reliability

ENGINE = "portfold/decision-5"


def native(data):
    return json.loads(JSONRenderer().render(data))


def digest(data):
    return hashlib.sha256(
        json.dumps(native(data), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def compare(workspace, report):
    fields = report["facts"]
    today = timezone.localdate()
    start = max(today, date.fromisoformat(fields["ready_on"])) if fields.get("ready_on") else today
    report["start"] = start
    if start.year >= 9999:
        raise ValidationError("请核对出运日期。")
    if (
        fields["origin"] == fields["destination"]
        or fields["equipment"] not in UNITS[fields["mode"]]
    ):
        report["block"] = "lane"
        return
    rates = list(
        Rate.objects.select_related(
            "agreement__quota__pool__delivery", "agreement__quota__customer"
        )
        .filter(
            space.private_rates(report["customer"]["id"]),
            workspace=workspace,
            active=True,
            valid_from__lte=today,
            valid_until__gte=start,
            buy__gt=0,
            sell__gt=0,
            **{k: fields[k] for k in (*LANE_FIELDS, "equipment", "category")},
        )
        .order_by("id")[:501]
    )
    if len(rates) > 500:
        report["block"] = "narrow"
        return
    if not rates:
        report["block"] = "rates"
        return
    performance = reliability(workspace, fields, {r.carrier for r in rates})
    missing = set()
    proposals = []
    contracts = {}
    deadline = date.fromisoformat(report["deadline"]) if report["deadline"] else None
    for rate in rates:
        v = getattr(rate, "agreement", None)
        bases = {rate.basis}
        if v:
            bases.add(v.quota.pool.measure)
        if bases & {Basis.KG, Basis.CHARGEABLE, Basis.WM} and not Decimal(
            fields.get("weight") or "0"
        ):
            missing.add("weight")
        if bases & {Basis.CBM, Basis.CHARGEABLE, Basis.WM} and not fields.get("volume"):
            missing.add("volume")
        try:
            quote = Quote(**candidate_values(rate, fields, report["customer"]))
            priced = breakdown(quote)
            prices = priced[0]
            info = None
            if v:
                pool = v.quota.pool
                if pool.pk not in contracts:
                    contracts[pool.pk] = (Route(pool), space.Balance(pool))
                route, ledger = contracts[pool.pk]
                info = space.commercial(
                    rate, quote, check=False, route=route, ledger=ledger, deadline=deadline
                )
                if v.extras:
                    prices = {**prices, **totals(quote)[rate.currency], "services": priced[1:]}
        except ValidationError:
            continue
        if not Decimal(prices["buy"]) or not Decimal(prices["sell"]):
            continue
        arrival = (
            date.fromisoformat(info["arrival"])
            if info
            else start + timedelta(days=rate.transit_days)
        )
        eligible = not deadline or arrival <= deadline
        if info:
            eligible = eligible and info["capacity_ok"] and info["within"]
        proposals.append(
            {
                "key": "price-" + str(rate.pk),
                "rate_id": rate.pk,
                "number": rate.number,
                "version": rate.version,
                "carrier": rate.carrier,
                "basis": rate.basis,
                "increment": str(rate.increment),
                "divisor": rate.divisor,
                "unit_buy": unit_text(rate.buy),
                "unit_sell": unit_text(rate.sell),
                "valid_until": rate.valid_until,
                "minimum_buy": unit_text(rate.minimum_buy),
                "minimum_sell": unit_text(rate.minimum_sell),
                **prices,
                "margin": str(Decimal(prices["sell"]) - Decimal(prices["buy"])),
                "arrival": arrival,
                "days": (arrival - start).days,
                **({"contract": info} if info else {}),
                "performance": performance[rate.carrier],
                "eligible": eligible,
                "recommended": False,
            }
        )
    report["unrated"] = len(rates) - len(proposals)
    report["offers"] = rank(proposals, report["objective"]["strategy"])
    report["alternatives_missing"] = sorted(missing)
    if not proposals:
        report["missing"] += sorted(missing)
        report["block"] = "missing" if missing else "rates"
    elif not any(r["eligible"] for r in proposals):
        report["block"] = (
            "capacity"
            if any(
                (p.get("contract") or {}).get("capacity_ok") is False
                or (p.get("contract") or {}).get("within") is False
                for p in proposals
            )
            else "deadline"
        )


def inquiry_plan(request, inputs, item, actor, priced):
    from ..loadsheet.review import needs_review

    require(request, DESK)
    data = extract_intake(request, inputs, item, actor)
    data.update(offers=[], actions=[], block="", unrated=0)
    if data["conflicts"]:
        data["block"] = "conflict"
    elif any(row["decision"] == "review" for row in data.get("model_checks", {}).values()):
        data["block"] = "model_review"
    elif needs_review(item, data["facts"]):
        data["block"] = "loadsheet"
    elif item and item.edition and not item.reviewed_by_id:
        data["block"] = "amendment"
    elif item and item.quotes.exclude(state="void").exists():
        data["block"] = "existing"
    elif data["missing"]:
        data["block"] = "missing"
    elif not priced:
        data["block"] = "desk"
    else:
        compare(request.workspace, data)
    data["questions"] = questions(data)
    if item and priced and data["offers"]:
        data["replacement"] = replacement_candidate(item)
    if data["offers"]:
        data["actions"] = [
            {
                "key": o["key"],
                "type": "quote",
                "reference": o["number"],
                "recommended": o["recommended"],
            }
            for o in data["offers"]
            if o["eligible"]
        ]
    source = (
        "brief-"
        + digest([item.source_hash if item else source_digest(inputs["text"]), "collect"])[:36]
    )
    if data["block"] and data["block"] not in (
        "existing",
        "conflict",
        "amendment",
        "loadsheet",
        "model_review",
    ):
        current = Task.objects.filter(
            workspace=request.workspace, source=source, completed_at=None
        ).first()
        if current:
            data["task"] = {"id": current.pk, "number": current.number}
        else:
            data["actions"] = [
                {
                    "key": "collect",
                    "type": "collect",
                    "source": source,
                    "due_on": timezone.localdate(),
                    "recommended": True,
                }
            ]
    facts = data["facts"]
    lane = (facts.get("origin") or "—") + " → " + (facts.get("destination") or "—")
    title = (
        (
            (data["customer"] or {}).get("name")
            or (item.subject if item else inputs["text"].splitlines()[0][:70])
        )
        + " · "
        + lane
    )
    return title[:240], data


def job_plan(request, inputs, item, priced):
    require(request, STAFF)
    job = workspace_job(request.workspace, pk=item.pk)
    info = job_context(job, request, shared=True)
    actions = []
    if job.stage not in Stage.terminal():
        for candidate in info["followups"]:
            if candidate["tab"] == "charges" and not priced:
                continue
            actions.append({**candidate, "type": "followup", "recommended": False})
    focus = inputs.get("followup_origin", {}).get("codes", [])
    if focus:
        available = next((row for code in focus for row in actions if row["code"] == code), None)
        if available and available["task"]:
            available = None
    else:
        available = next((row for row in actions if not row["task"]), None)
    if available:
        available["recommended"] = True
    risk = None
    if job.consol_id:
        risk = reliability(request.workspace, info, {job.consol.carrier}, current=job.consol)[
            job.consol.carrier
        ]
    if not priced:
        info["totals"] = {}
    if job.owner and (
        not job.owner.active or not job.owner.user.is_active or job.owner.role not in STAFF
    ):
        owner = None
    else:
        owner = job.owner_id
    return job.number + " · " + job.customer_name, {
        "facts": {
            k: info[k]
            for k in (
                "mode",
                "direction",
                "origin",
                "destination",
                "category",
                "equipment",
                "quantity",
                "goods",
                "weight",
                "volume",
                "stage",
                "hbl",
                "packages",
            )
        },
        "source": {
            "id": job.pk,
            "number": job.number,
            "version": job.version,
            "owner": owner,
            "consol_version": job.consol.version if job.consol_id else None,
        },
        "customer": {"id": job.customer_id, "name": job.customer_name},
        "performance": risk,
        "actions": actions,
        "next": next_step(job),
        "discrepancies": info["discrepancies"],
        "stage_label": stage_words(job),
        "summary": job_answer(info, "", inputs["lang"] == "en", job=job),
        "draft": job_answer(notice_facts(info), "draft", inputs["lang"] == "en", job=job),
        "open_tasks": info["tasks"],
        "scheduled": notice_facts(info).get("sailing"),
        "block": "" if available else "clear",
        "versions": [[d.pk, d.version] for d in job.documents.all()],
        "_watch": observe(job, info),
    }


def build(request, inputs, actor, priced=None):
    item = resolve_subject(request, inputs)
    if inputs.get("bill"):
        from .billplans import analyze

        kind = "bill"
        priced = True
        title, data = analyze(request, item)
    elif isinstance(item, Shipment):
        kind = "job"
        if priced is None:
            priced = request.commercial
        title, data = job_plan(request, inputs, item, priced)
        if currency := inputs.get("profit_currency"):
            from .margin import plan

            if not priced:
                from rest_framework.exceptions import PermissionDenied

                raise PermissionDenied()
            plan(request, item, inputs, data)
            title = f"{title} · {currency} " + ("Margin" if inputs["lang"] == "en" else "毛利复核")
    else:
        kind = "quote"
        if priced is None:
            priced = request.member.role in SALES
        title, data = inquiry_plan(request, inputs, item, actor, priced)
    data.update(
        day=timezone.localdate(), engine="portfold/decision-3" if kind == "bill" else ENGINE
    )
    data = native(data)
    signature = digest(
        [request.workspace.pk, request.workspace.version, inputs, kind, priced, title, data]
    )
    return {
        "kind": kind,
        "title": title[:240],
        "priced": priced,
        "customer_id": (data.get("customer") or {}).get("id"),
        "enquiry": item if kind == "quote" else None,
        "shipment": item if kind == "job" else None,
        "bill": item if kind == "bill" else None,
        "instruction": inputs["text"],
        "inputs": inputs,
        "brief": data,
        "signature": signature,
    }
