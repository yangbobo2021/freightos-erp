# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Reviews are serialized by the company lock. A suggestion alone never issues a business command."""

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..access import SALES, STAFF, Conflict, next_number, record_event, require, revise, scoped
from ..commercial import QuoteSerializer
from ..correspondence import collect_fields
from ..models import Brief, Customer, Enquiry, Membership, Rate, Task
from ..pricing import candidate_values
from ..recall import validate_recall
from ..sales import service as pipeline
from ..workflow import TaskSerializer
from .engine import build
from .intake import source_digest, validate_payload


def propose(request, previous=None, *, forwarded=None, continued=False, priced=None):
    payload = validate_payload(request.data if forwarded is None else forwarded)
    result = build(request, payload, request.member, priced)
    return persist(request, result, previous, continued=continued)


def persist(request, result, previous=None, *, continued=False):
    item = Brief.objects.create(
        workspace=request.workspace,
        number=next_number(request.workspace, "AI"),
        previous=previous,
        actor=request.member,
        **result,
    )
    if previous and not continued:
        revise(
            previous,
            state="superseded",
            rationale=request.data.get("reason", "")[:600]
            if isinstance(request.data.get("reason"), str)
            else "",
        )
        record_event(request, previous, "replan", replacement=item.number)
    record_event(
        request,
        item,
        "propose",
        kind=item.kind,
        digest=item.signature,
        engine=item.brief["engine"],
        references=[r.get("reference") or r.get("code") for r in item.brief["actions"]],
        previous=previous.number if previous else None,
    )
    return item


def persist_source(request, plan):
    original = plan.enquiry
    if not original:
        text = plan.instruction
        subject = text.splitlines()[0][:220]
        # The title mirrors the first line. Do not count that line as a second source.
        fields, candidates = collect_fields("", text, [])
        original = Enquiry.objects.create(
            workspace=request.workspace,
            number=next_number(request.workspace, "E"),
            source_hash=source_digest(text),
            subject=subject,
            body=text,
            fields=fields,
            candidates=candidates,
        )
        from ..rfq.routing import register

        register(original, actor=request.member)
        record_event(request, original, "receive", from_brief=plan.number, attachments=0)
    return original


def make_quote(request, plan, choice):
    require(request, SALES)
    facts = plan.brief["facts"]
    customer = scoped(request, Customer, plan.customer_id)
    mail = persist_source(request, plan)
    memory = plan.brief.get("memory")
    cited = [
        k
        for k, v in plan.brief["sources"].items()
        if v == "memory"
        or (
            v == "user"
            and memory
            and k in memory["suggestions"]
            and k in plan.brief["changes"]
            and plan.brief["changes"][k][0] == memory["suggestions"][k]["value"]
        )
    ]
    recalled, evidence = validate_recall(
        {
            "keys": cited,
            "signature": memory["signature"],
        }
        if memory and cited
        else None,
        mail,
        customer,
        facts,
        overrides=plan.inputs.get("fields", {}),
    )
    record_event(
        request,
        mail,
        "review",
        before=mail.fields,
        after=facts,
        customer_before=mail.customer_id,
        customer_after=customer.pk,
        plan=plan.number,
        manual=plan.brief["changes"],
        **(
            {
                "reading": plan.inputs["reading"],
                "model_decisions": {
                    k: v["decision"] for k, v in plan.brief.get("model_checks", {}).items()
                },
            }
            if plan.inputs.get("reading")
            else {}
        ),
        confirmed=[
            k
            for k in plan.brief["changes"]
            if len(plan.brief.get("source_values", {}).get(k, [])) > 1
        ],
        **evidence,
    )
    revise(
        mail,
        fields=facts,
        customer=customer,
        state="reviewed",
        reviewed_by=request.member,
        reviewed_at=timezone.now(),
        recalled=recalled,
    )
    option = next(r for r in plan.brief["offers"] if r["key"] == choice["key"])
    rate = scoped(request, Rate, option["rate_id"])
    payload = candidate_values(rate, facts, plan.brief["customer"])
    payload["customer"] = payload.pop("customer_id")
    form = QuoteSerializer(
        data={
            **payload,
            **plan.brief.get("replacement", {}),
            "rate": rate.pk,
            "rate_version": option["version"],
            "enquiry": mail.pk,
            "enquiry_version": mail.version,
        },
        context={"request": request},
    )
    form.is_valid(raise_exception=True)
    quote = form.save(workspace=request.workspace, number=next_number(request.workspace, "Q"))
    if (form.data["totals"] or {}).get(rate.currency) != {
        k: option[k] for k in ("buy", "sell", "margin")
    }:
        raise Conflict("报价复算结果与预览不一致。")
    record_event(
        request,
        quote,
        "create",
        plan=plan.number,
        rate=option["number"],
        rate_version=option["version"],
        calculation=form.data["breakdown"],
    )
    revise(mail, state="quoted")
    record_event(request, mail, "quote", quote=quote.number)
    return {"enquiry": mail, "quote": quote}


def make_task(request, plan, choice):
    if choice["type"] == "collect":
        source = persist_source(request, plan)
        missing = plan.brief["missing"]
        action = "补齐委托信息" if missing else "核对运价和可用舱位"
        if plan.inputs["lang"] == "en":
            action = "Check missing information" if missing else "Check rates and availability"
        task = Task.objects.create(
            workspace=request.workspace,
            number=next_number(request.workspace, "T"),
            owner=request.member,
            title=f"{action} · {source.number}",
            due_on=choice["due_on"],
            source=choice["source"],
            work_link=f"/inbox/{source.pk}",
            customer_draft=plan.brief.get("questions", {}),
            notes=(" / ".join(missing) or plan.brief["block"]) + " · " + source.number,
        )
        record_event(request, source, "follow_up", task=task.number, plan=plan.number)
        data = {"enquiry": source}
    else:
        owner = (
            Membership.objects.filter(
                pk=choice.get("owner"),
                workspace=request.workspace,
                active=True,
                user__is_active=True,
                role__in=STAFF,
            ).first()
            or request.member
        )
        review_currency = plan.inputs.get("profit_currency")
        form = TaskSerializer(
            data={
                "title": choice["title"][plan.inputs["lang"] == "en"],
                "notes": choice["notes"],
                "owner": owner.pk,
                "priority": choice["priority"],
                "due_on": choice["due_on"],
                "shipment": plan.shipment_id,
                **({} if review_currency else {"followup": choice["key"]}),
            },
            context={"request": request},
        )
        form.is_valid(raise_exception=True)
        task = form.save(
            workspace=request.workspace,
            number=next_number(request.workspace, "T"),
            **({"source": "issue-margin-" + review_currency} if review_currency else {}),
            customer_draft={plan.inputs["lang"]: plan.brief["draft"]}
            if choice["tab"] != "charges"
            else {},
        )
        record_event(
            request,
            plan.shipment,
            "assign",
            task=task.number,
            source=task.source,
            owner=owner.pk,
            plan=plan.number,
        )
        data = {}
    record_event(request, task, "create", plan=plan.number, owner=task.owner_id, source=task.source)
    return {**data, "task": task}


def recheck(request, plan):
    if plan.state != "review":
        raise Conflict("只能执行仍待确认的方案。")
    try:
        if plan.kind == "prebill":
            from .prebill.analysis import analyze

            current = analyze(request, plan.inputs)
        else:
            current = build(request, plan.inputs, plan.actor, plan.priced)
    except ValidationError as error:
        raise Conflict("原始业务有变化，请重新规划。") from error
    if plan.signature != current["signature"]:
        raise Conflict("来源、方案或业务版本已有变化，请重新规划。")
    return current


def execute(request, plan, key, reason):
    from .referrals import authorize, close

    assigned = authorize(request, plan, "review")
    current = recheck(request, plan)
    choice = next(
        (r for r in current["brief"]["actions"] if r["key"] == key and not r.get("task")), None
    )
    if not choice:
        raise ValidationError("请选择可用的行动。")
    if (
        choice["type"] == "quote"
        and current["brief"]["objective"]["source"] == "ambiguous"
        and not reason
    ):
        raise ValidationError("本次目标有否定或冲突，请注明核实依据或明确选择策略后重算。")
    if not choice["recommended"] and not reason:
        raise ValidationError("请填写改选方案的依据。")
    if choice["type"] == "prebill":
        from .prebill.service import apply

        result = apply(request, plan, choice, reason)
    elif choice["type"] == "finance":
        from .billplans import apply

        result = apply(request, plan, choice, reason)
    elif choice["type"] == "quote":
        result = make_quote(request, plan, choice)
    else:
        result = make_task(request, plan, choice)
    revise(
        plan,
        state="done",
        action=key,
        selected_by=request.member,
        selected_at=timezone.now(),
        rationale=reason,
        **result,
    )
    close(request, plan, assigned, "executed", reason)
    record_event(
        request,
        plan,
        "execute",
        choice=key,
        override=not choice["recommended"] or bool(plan.run_id and plan.run.snapshot["remaining"]),
        reason=reason,
        results={k: v.number for k, v in result.items()},
    )


def withdraw(request, plan, reason):
    if plan.run_id:
        raise ValidationError("请从制单批次逐张核对并更正原账单。")
    if plan.bill_id:
        raise ValidationError("请从资金申请或应收跟进中更正财务记录。")
    if (
        plan.state != "done"
        or plan.outcome
        or plan.assessments.exists()
        or getattr(plan, "replacement", None)
    ):
        raise ValidationError("仅可撤回尚未评价且未被后续采用的执行结果。")
    if plan.quote_id:
        require(request, SALES)
        quote = plan.quote
        if quote.state != "draft" or quote.version != 1:
            raise Conflict("报价已有后续处理，不能撤回。")
        revise(quote, state="void")
        record_event(request, quote, "void", reason=reason, plan=plan.number)
        pipeline.changed(request, quote, "withdraw")
        mail = plan.enquiry
        if mail and mail.state == "quoted" and not mail.quotes.exclude(state="void").exists():
            revise(mail, state="reviewed")
            record_event(request, mail, "reopen", reason=reason, plan=plan.number)
    elif plan.task_id:
        task = plan.task
        if task.completed_at or task.version != 1:
            raise Conflict("任务已变更，不能撤回。")
        revise(task, completed_at=timezone.now(), resolution=reason)
        record_event(request, task, "cancel", reason=reason, plan=plan.number)
    else:
        raise ValidationError("无可撤回的结果。")
    revise(
        plan,
        state="withdrawn",
        feedback=reason,
        settled_by=request.member,
        settled_at=timezone.now(),
    )
    record_event(request, plan, "withdraw", reason=reason)
