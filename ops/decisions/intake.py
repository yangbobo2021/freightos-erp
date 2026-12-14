# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Normalize supported objectives and keep field evidence separate from a model's proposal."""

import hashlib
import re
from unicodedata import normalize as normalized_text

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from ..access import scoped
from ..airports import airport_code
from ..checks import normalize
from ..directory.match import identify as identify_customer
from ..documents import conflicts
from ..extraction import MAIL_KEYS, extract, normalize_fields, observations
from ..models import Audit, Customer, Enquiry, Shipment
from ..money import digits
from ..questions.accounts import BILL, EXTERNAL
from ..questions.references import SERVICE_CODE
from ..reading.grid import mail_notes, notices
from ..reading.provider import REVISION, decisions
from ..recall import context as recall_customer
from ..recall import examine
from .scoring import POLICIES, identify

NUMBER = re.compile(r"(?<![A-Z0-9])([SE]\d{7,20})(?![A-Z0-9])", re.I)
EMAIL = re.compile(r"(?<![\w.])([A-Za-z0-9_+.-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,})(?![a-zA-Z])")
REQUIRED = (
    "mode",
    "direction",
    "origin",
    "destination",
    "category",
    "equipment",
    "quantity",
    "goods",
)


def validate_payload(payload):
    class Prompt(serializers.Serializer):
        text = serializers.CharField(max_length=12000, allow_blank=True, default="")
        as_enquiry = serializers.BooleanField(required=False)
        profit_currency = serializers.RegexField("^[A-Z]{3}$", required=False)
        bill = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
        source = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
        shipment = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
        customer = serializers.IntegerField(
            min_value=1, max_value=2**63 - 1, required=False, allow_null=True
        )
        fields = serializers.DictField(
            child=serializers.CharField(allow_blank=True, max_length=220), default=dict
        )
        strategy = serializers.ChoiceField(choices=POLICIES, allow_blank=True, default="")
        use_history = serializers.BooleanField(default=True)
        deadline = serializers.DateField(allow_null=True, required=False)
        reading = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
        lang = serializers.ChoiceField(choices=("zh", "en"), default="zh")

    form = Prompt(data=payload)
    form.is_valid(raise_exception=True)
    values = dict(form.data)
    # A missing key permits inference. Explicit null clears a proposed value.
    for key in ("source", "shipment", "deadline", "reading", "customer", "profit_currency"):
        if key not in payload:
            values.pop(key, None)
    if code := values.get("profit_currency"):
        digits(code)
        if (
            not values.get("shipment")
            or values["text"]
            or any(
                values.get(k)
                for k in (
                    "bill",
                    "source",
                    "as_enquiry",
                    "reading",
                    "customer",
                    "fields",
                    "strategy",
                    "deadline",
                )
            )
        ):
            raise ValidationError("毛利复核请选择一张单票及对应原币。")
    if values.get("as_enquiry") and (
        not values["text"] or any(values.get(k) for k in ("bill", "shipment", "source"))
    ):
        raise ValidationError("按委托原文处理时请只提供本次委托，不要同时指定原业务。")
    if values.get("bill"):
        if any(
            values.get(k)
            for k in (
                "text",
                "customer",
                "reading",
                "source",
                "shipment",
                "fields",
                "strategy",
                "deadline",
            )
        ):
            raise ValidationError("账单研判请单独选择一张账单。")
        return values
    if not (values["text"] or values.get("source") or values.get("shipment")):
        raise ValidationError("请粘贴委托、选择来件或单票。")
    if values.get("shipment") and values.get("source"):
        raise ValidationError("请将来件和独立单票分开处理。")
    if set(values["fields"]) - set(MAIL_KEYS):
        raise ValidationError("存在不支持的委托字段。")
    return values


def resolve_subject(request, inputs):
    if inputs.get("bill"):
        from .billplans import resolve

        return resolve(request, inputs["bill"])
    if inputs.get("source"):
        return scoped(request, Enquiry, inputs["source"])
    if inputs.get("shipment"):
        return scoped(request, Shipment, inputs["shipment"])
    # Subject detection never turns an invoice request into an enquiry. An explicit
    # instruction to review pasted mail treats all references in that body as data.
    text = normalized_text("NFKC", inputs["text"])
    if not inputs.get("as_enquiry") and SERVICE_CODE.search(text):
        raise ValidationError("请用业务查询核对工单或交接号，或明确选择按委托原文处理。")
    if not inputs.get("as_enquiry") and (BILL.search(text) or EXTERNAL.search(text)):
        raise ValidationError("请用业务查询核对账单，或明确选择按委托原文处理。")
    codes = set() if inputs.get("as_enquiry") else set(NUMBER.findall(text.upper()))
    if len(codes) > 1:
        raise ValidationError("请一次核实一个业务编号。")
    if codes:
        code = codes.pop()
        cls = Shipment if code.startswith("S") else Enquiry
        item = cls.objects.filter(workspace=request.workspace, number=code).first()
        if not item:
            raise ValidationError("本公司未找到所指业务记录。")
        return item
    return Enquiry.objects.filter(
        workspace=request.workspace, source_hash=source_digest(inputs["text"])
    ).first()


def source_digest(text):
    return hashlib.sha256(("workbench\n" + text.strip()).encode()).hexdigest()


def customer_link(request, inputs, subject, text):
    firm = None
    method = ""
    if subject and subject.customer_id:
        if "customer" in inputs and inputs["customer"] != subject.customer_id:
            raise ValidationError("客户与委托记录不一致，请先核对来件。")
        firm = subject.customer
        method = "source"
    elif "customer" in inputs:
        if inputs["customer"]:
            firm = scoped(request, Customer, inputs["customer"])
        method = "user"
    else:
        emails = [subject.sender] if subject and subject.sender else EMAIL.findall(text)[:5]
        firm = identify_customer(request.workspace, text, emails)
        if firm:
            method = "match"
    if firm and not firm.active:
        raise ValidationError("所选客户已停用。")
    return firm, method


def source_text(inputs, subject):
    return (subject.subject + "\n" + subject.body) if subject else inputs["text"]


def source_facts(text, subject):
    if subject:
        pending = conflicts(subject) if not subject.reviewed_by_id else []
        known = {key: value for key, value in subject.fields.items() if key not in pending}
        return known, subject.candidates, pending
    rows = observations(text)
    proof = {k: [{"source": "paste", **row} for row in choices] for k, choices in rows.items()}
    return (
        {k: opts[0]["value"] for k, opts in rows.items() if len(opts) == 1},
        proof,
        [k for k, opts in rows.items() if len(opts) > 1],
    )


def source_summary(choices):
    """Bound signatures on long reply chains. Full provenance stays on the enquiry."""
    summary = {}
    for key, rows in choices.items():
        if not rows:
            continue
        if len(rows) > 12:
            rows = [*rows[:6], *rows[-6:-1], {**rows[-1], "truncated": True}]
        summary[key] = rows
    return summary


def extract_intake(request, inputs, subject, actor):
    if subject and subject.state in ("won", "archived"):
        raise ValidationError("来件已转单或已归档。")
    text = source_text(inputs, subject)
    facts, choices, pending = source_facts(text, subject)
    origins = {k: "source" if subject else "text" for k in facts}
    firm, method = customer_link(request, inputs, subject, text)
    proposals = {}
    provider = None
    checks = {}
    if inputs.get("reading"):
        reading = scoped(request, Audit, inputs["reading"])
        scope = subject or request.workspace
        if (
            reading.user_id != actor.user_id
            or reading.action != "brief_extract"
            or reading.resource != scope._meta.model_name
            or reading.target != scope.pk
            or reading.changes.get("schema") != REVISION
            or reading.changes.get("input") != source_digest(text)
            or reading.changes.get("version") != (subject.version if subject else None)
        ):
            raise ValidationError("识别结果与当前原文或操作人不符。")
        provider = reading.changes["model"]
        proposals = reading.changes["fields"]
        checks = reading.changes["checks"]
    memory = scope_info = None
    if subject and firm and inputs.get("use_history", True):
        customer = recall_customer(subject)
        if customer and customer["id"] == firm.pk:
            memory, scope_info = examine(subject, inputs["fields"], customer=customer)
    if memory:
        for key, detail in memory["suggestions"].items():
            if not facts.get(key) and key not in choices and key not in checks:
                origins[key] = "memory"
                facts[key] = detail["value"]
    raw = {**facts, **inputs["fields"]}
    if raw.get("mode") == "air":
        for key in ("origin", "destination"):
            if raw.get(key):
                raw[key] = airport_code(raw[key].upper())
    corrected = normalize_fields(raw, MAIL_KEYS)
    changes = {}
    for key in inputs["fields"]:
        if corrected.get(key) != facts.get(key):
            changes[key] = [facts.get(key), corrected.get(key)]
            origins[key] = "user"
    sheet_sources = {}
    if subject:
        for key in ("packages", "weight", "volume"):
            matches = [
                {"source": option["source"], "digest": option["loadsheet"]}
                for option in subject.candidates.get(key, [])
                if option.get("loadsheet")
                and normalize(key, option["value"]) == normalize(key, corrected.get(key))
            ]
            if matches:
                sheet_sources[key] = matches
                if origins.get(key) == "source":
                    origins[key] = "loadsheet"
    unresolved = pending if subject else [key for key in pending if not corrected.get(key)]
    dispositions = decisions(checks, facts, corrected, inputs["fields"], unresolved, subject)
    missing = [k for k in REQUIRED if not corrected.get(k)]
    if not firm:
        missing.append("customer")
    due = inputs.get("deadline")
    if subject and inputs["text"] and "deadline" not in inputs and inputs["text"] != text:
        due = extract(inputs["text"], ("deliver_by",)).get("deliver_by")
    if requested := corrected.get("deliver_by"):
        due = min(due, requested) if due else requested
    update = None
    if subject and subject.edition:
        update = (
            subject.replies.filter(edition=subject.edition)
            .values("body", "subject", "sender", "edition")
            .get()
        )
        update["body"] = update["body"][:800]
    table_notes = mail_notes(subject) if subject else notices(text, "paste")
    target = identify(
        inputs["text"] or text,
        inputs.get("strategy"),
        firm,
        corrected,
        actor=actor,
        subject=subject,
        use_history=inputs.get("use_history", True),
        latest=update["body"] if update and not inputs["text"] else "",
    )
    return {
        "facts": corrected,
        "sources": origins,
        "source_values": source_summary(choices),
        **({"table_notes": table_notes} if table_notes else {}),
        **({"sheet_sources": sheet_sources} if sheet_sources else {}),
        "changes": changes,
        "reading": provider,
        "hints": proposals,
        **({"model_checks": dispositions} if dispositions else {}),
        "memory": memory,
        **({"history_scope": scope_info} if scope_info else {}),
        "customer": {
            "id": firm.pk,
            "number": firm.number,
            "name": firm.name,
            "version": firm.version,
            "method": method,
        }
        if firm
        else None,
        "source": {
            "id": subject.pk,
            "number": subject.number,
            "version": subject.version,
            "state": subject.state,
            "subject": subject.subject,
            "sender": subject.sender,
            "excerpt": subject.body[:800],
            "latest": update,
        }
        if subject
        else None,
        "missing": missing,
        "conflicts": unresolved,
        "objective": target,
        "deadline": due,
    }
