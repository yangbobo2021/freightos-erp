# SPDX-FileCopyrightText: 2026 yangbobo2021
"""A bounded plan → observation → optional review → answer loop for the work assistant."""

from copy import copy

from django.conf import settings
from django.http import Http404
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from ...assistant import ProviderError
from .. import guide, targets
from . import (
    advice,
    calendar,
    deliberation,
    destinations,
    evidence,
    intent,
    knowledge,
    live,
    responsibility,
    runtime,
)
from .registry import title

REASONS = {
    "format": (
        "这一项的模型回复格式不完整，无法安全采用。",
        "This part of the model response was incomplete and could not be used.",
    ),
    "dependency": (
        "请先核实前一项所需的依据，再继续这一步。",
        "Resolve the required earlier step before proceeding.",
    ),
    "comparison": (
        "当前缺少同服务、同币种的有效回价组合，无法确认差额。",
        "No eligible pair shares a service and currency. The difference is unverified.",
    ),
    "uncovered": (
        "这部分要求没有对应的回答，请保留原条件单独追问。",
        "This part has no answer yet. Ask it separately with its constraints.",
    ),
    "unsupported": (
        "尚未找到适用且有权查看的业务依据。",
        "No applicable, authorised evidence was found.",
    ),
    "method": (
        "只有概念说明，尚未核实所需的操作入口。",
        "Only a definition is available. The required steps are unverified.",
    ),
    "selection": (
        "请选择一份对应的业务，再核对当前条件。",
        "Select one applicable record to check current conditions.",
    ),
    "scope": (
        "还不能完整核实这一项的对象和范围，没有扩大查询。",
        "The exact scope could not be verified. No broader query ran.",
    ),
    "unsafe": (
        "模型说明无法核实，仅保留可查证的依据。",
        "The model explanation is unverified. Only sourced evidence is shown.",
    ),
    "conflict": (
        "这组依据不足以解释原问题，请核对办理目标。",
        "The evidence does not answer this request. Check the intended outcome.",
    ),
    "draft": (
        "这里只能定位办理入口，请在原业务页面准备草稿。",
        "Open the business page to prepare this draft.",
    ),
    "limit": (
        "已达到本轮核查数量上限，请分开核查剩余事项。",
        "The per-turn check limit was reached. Verify the remaining items separately.",
    ),
    "unavailable": (
        "模型未完成本次核查，暂时无法确认这项操作。",
        "The model did not complete the check. This operation remains unverified.",
    ),
}


def issue(row, q, reason):
    row.update(status="pending", reason=reason, note=q.t(*REASONS[reason]), text="")


def missing(q, i, part, reason="uncovered"):
    row = dict(parts=[i], subject=part, kind="clarify", cards=[], reads=[], text="")
    issue(row, q, reason)
    return row


def available(ctx, q, goal, parts, results, rows):
    if goal.get("invalid"):
        ids = goal["parts"] or [i for i in parts if not any(i in r["parts"] for r in rows)]
        ids = ids or list(parts)
        return dict(
            missing(q, ids[0], "\n".join(parts[i] for i in ids), "format"),
            parts=ids,
            order=len(rows) + 1,
        )
    kind = goal["kind"]
    limits = [i for i in goal.get("limits", []) if i not in goal["parts"]]
    source = "\n".join(parts[i] for i in sorted([*goal["parts"], *limits]))
    row = dict(
        parts=goal["parts"],
        limits=limits,
        after=goal.get("after", []),
        order=len(rows) + 1,
        subject=source,
        kind=kind,
        status="grounded",
        cards=[],
        reads=[],
        text="",
    )
    if any(rows[i - 1]["status"] != "grounded" for i in row["after"]):
        issue(row, q, "dependency")
        return row
    keys = goal["keys"]
    if any(key.startswith(destinations.PREFIX) for key in keys):
        if kind != "open":
            return destinations.blocked(row, q, "mismatch")
        return destinations.planned(ctx, q, row, goal, results)
    if kind == "open" and len(row["parts"]) == 1:
        # Legacy tool advice cannot turn a generic page request into a data read.
        # A fully grounded literal is still usable, attributed to the directory.
        phrase = targets.target(source)
        candidates = ctx.view_index.matches(phrase) if phrase else set()
        if candidates and not limits:
            if len(candidates) != 1:
                return destinations.blocked(row, q, "choice")
            if len(keys) != 1 or (keys[0] not in ctx.reads and not ctx.catalog.category(keys[0])):
                return destinations.blocked(row, q, "unknown")
            row["binding"] = "directory"
            row["proposed_tool"] = keys[0]
            return destinations.present(ctx, q, row, next(iter(candidates)), results)
        # Some plans label an operational entry point as "open". Without
        # a page request it must still undergo the ordinary evidence checks
        # below. Only prepare can bind a form. A data read cannot use this path.
        operational = (
            not phrase
            and len(keys) == 1
            and ctx.catalog.category(keys[0]) in ("action", "path")
            and keys[0] not in ctx.reads
        )
        if keys != ["adjust_view"] and not operational:
            return destinations.blocked(row, q, "conditions" if phrase else "unknown")
    prose = goal["text"].strip()
    valid = deliberation.permitted_text(prose)
    if kind in ("talk", "clarify"):
        question_only = prose.endswith(("?", "？")) and len(deliberation.passages(prose)) == 1
        if keys or not prose or not valid or (kind == "clarify" and not question_only):
            issue(row, q, "unsupported" if valid else "unsafe")
        else:
            row.update(status="conversation" if kind == "talk" else "pending", text=prose)
        return row
    if not keys:
        issue(row, q, "unsupported")
        return row
    observed = {p.observation for p in ctx.catalog.paths.values() if p.observation}
    observed.update((responsibility.TOOL, "get_enquiry_status"))
    for key in keys:
        path = ctx.catalog.paths.get(key)
        # An inspection of an actual stage needs the records behind it.
        # Only a stage present in the original request may bind this read.
        if (
            kind in ("inspect", "read")
            and responsibility.TOOL in ctx.reads
            and key.startswith("rfq.")
            and key[4:] in responsibility.stages_in(q.text)
            and key in ctx.catalog.terms
            and len(keys) == 1
        ):
            key = responsibility.TOOL
        if kind in ("inspect", "read") and path and path.observation:
            key = path.observation
        if key in ctx.reads:
            if kind not in ("read", "open", "prepare") and not (
                kind == "inspect" and key in observed
            ):
                issue(row, q, "method")
                continue
            if len(results) >= 6:
                issue(row, q, "limit")
                continue
            try:
                result = live.read(
                    ctx,
                    q,
                    key,
                    responsibility.source_text(key, q.text, source)
                    if kind != "prepare"
                    else q.text,
                    editable=kind == "prepare",
                )
            except (calendar.Unclear, ValidationError, NotFound, PermissionDenied, Http404):
                result = None
            if not result or not result.get("answer"):
                issue(row, q, "scope")
                continue
            proof = result.get("proof") or {}
            category = (proof.get("rfq") or {}).get("comparison")
            if category in ("different_services_or_currencies", "insufficient_eligible_bids"):
                issue(row, q, "comparison")
            if result.get("interaction") and any(v.get("interaction") for v in results):
                issue(row, q, "scope")
                continue
            results.append(result)
            row["reads"].append(
                dict(
                    tool=key,
                    text=result["answer"],
                    title=proof.get("title", ""),
                    to=proof.get("to", ""),
                    index=len(results) - 1,
                    comparison=category,
                    delivery=(proof.get("rfq") or {}).get("delivery"),
                )
            )
            if not (
                result.get("interaction")
                or proof.get("to")
                or proof.get("rows")
                or proof.get("report")
                or proof.get("calendar")
                or proof.get("agenda")
                or proof.get("rfq")
                or proof.get("ownership")
                or key in ("get_me", "get_work_context", "read_report")
            ):
                issue(row, q, "scope")
            continue
        card = ctx.catalog.card(key)
        if not card:
            issue(row, q, "unsupported")
            continue
        if kind == "read" and not (key in ctx.catalog.paths and ctx.catalog.paths[key].inspect):
            issue(row, q, "scope")
            continue
        if card["category"] == "term" and kind not in ("define", "open"):
            if not any(ctx.catalog.category(k) in ("path", "action") for k in keys):
                issue(row, q, "method")
            continue
        # A follow-on cited as guidance does not acquire another record,
        # displace a numbered choice or become an implicit draft.
        related = bool(
            kind == "how"
            and len(goal["parts"]) == 1
            and row["cards"]
            and key in row["cards"][0]["follows"]
        )
        if card["category"] != "term":
            try:
                card = evidence.inspect(ctx, key, kind == "prepare", source, related=related)
                if related:
                    card["related"] = True
                    row["cards"].append(card)
                    continue
                if (
                    kind == "prepare"
                    and not card.get("document")
                    and not card.get("issue")
                    and card.get("command")
                    and not card.get("selection_required")
                    and not any(r.get("interaction") for r in results)
                    and (bound := live.form(ctx, q, card["command"]))
                ):
                    results.append(bound)
                    card["form_ready"] = True
            except (ValidationError, NotFound, PermissionDenied, Http404):
                issue(row, q, "scope")
                continue
            if kind in ("read", "inspect", "prepare") and card.get("selection_required"):
                issue(row, q, "selection")
            elif card.get("issue") and row["status"] != "pending":
                row["status"] = "blocked"
            elif kind == "prepare" and not (card.get("document") or card.get("form_ready")):
                issue(row, q, "draft")
            elif kind in ("read", "inspect") and not card.get("record"):
                issue(row, q, "scope")
        row["cards"].append(card)
    if evidence.system_result(row):
        # A method can be explained before selection, but a draft operation
        # never proves contact. The same directory supplies both the model's
        # capability descriptions and the user's verified instructions.
        if row["status"] == "grounded" and kind in ("how", "open"):
            documents = [
                description
                for card in row["cards"]
                if not card.get("related")
                and card.get("selection_required")
                and (description := ctx.catalog.draft_description(card["key"]))
            ]
            if documents:
                if valid and evidence.sourced_labels(prose, row["cards"], source):
                    row["text"] = "\n".join(documents)
                else:
                    issue(row, q, "unsafe")
        return row
    if row["status"] not in ("pending", "blocked") and kind != "read" and not row["reads"]:
        if valid and evidence.sourced_labels(prose, row["cards"], source):
            row["text"] = prose
        else:
            issue(row, q, "unsafe")
    return row


def check_gaps(ctx, q, rows, parts):
    """Scheduling coverage is independent from whether the provider returned valid JSON."""
    seen, answered = set(), set()
    for row in rows:
        scope = row["parts"] + row.get("limits", [])
        questions = sum(parts[i].endswith(("?", "？")) for i in scope)
        # Principal requests need independent support even without question
        # marks. Context clauses may still be shared by a real observation.
        if row["kind"] in ("how", "define", "open"):
            questions = max(questions, len(row["parts"]))
        sources = frozenset(c["key"] for c in row["cards"] if not c.get("related"))
        if (
            not row["reads"]
            and row["status"] != "pending"
            and row["kind"] in ("how", "define", "open", "inspect")
            and (
                len(sources) < questions
                and questions > 1
                or sources
                and (row["kind"], sources) in answered
                and not seen.intersection(scope)
            )
        ):
            # A shared high-level subject must not absorb distinct requests.
            issue(row, q, "conflict")
        answered.add((row["kind"], sources))
        seen.update(scope)
    for i, part in parts.items():
        if i not in seen:
            rows.append(missing(q, i, part))
    # Keep a prerequisite before any step depending on it, even when the
    # user stated background first. Only earlier plan nodes are valid edges.
    pending = sorted(rows, key=lambda row: min(row["parts"]))
    done = set()
    rows.clear()
    while pending:
        i = next(n for n, row in enumerate(pending) if set(row.get("after", ())) <= done)
        row = pending.pop(i)
        rows.append(row)
        if row.get("order"):
            done.add(row["order"])

    # One verified before/after table per observation, even if the same
    # question also asks for the method. Keep each distinct answer and route.
    displayed = set()
    for row in sorted(rows, key=lambda r: r["kind"] not in ("inspect", "read")):
        for card in row["cards"]:
            if not card.get("impact") or not card.get("record"):
                continue
            ref = (card["key"], card["record"], card["version"], card["to"])
            if ref in displayed:
                card.pop("impact")
                card.pop("summary", None)
            displayed.add(ref)


def protect_dependents(q, rows):
    """Coverage or review can invalidate an earlier proposal after planning."""
    verified = set()
    for row in rows:
        if set(row.get("after", ())) - verified:
            issue(row, q, "dependency")
        if row["status"] == "grounded" and row.get("order"):
            verified.add(row["order"])
        if row["status"] == "pending":
            row.pop("reviewed", None)
            for item in row["cards"]:
                item.pop("form_ready", None)
                item.pop("document", None)


def feedback(ctx, q, parts, rows):
    observations = {}
    for i, row in enumerate(rows, 1):
        if row["status"] not in ("grounded", "blocked"):
            continue
        observations[i] = dict(
            parts=row["parts"],
            limits=row["limits"],
            kind=row["kind"],
            cards=[evidence.describe(c) for c in row["cards"]],
            # Never include the text, location or amounts of a live result.
            tools=[r["tool"] for r in row["reads"]],
            verified_locally=[details for r in row["reads"] if (details := live.disclosure(r))],
            comparisons=[r["comparison"] for r in row["reads"] if r.get("comparison")],
        )
        if target := row.get("proposed_view"):
            observations[i]["view"] = dict(
                key=target, title=destinations.name(ctx.view_index.views[target], q.en)
            )
    if not observations or not ctx.prefs.get("review_steps"):
        return False
    try:
        review = deliberation.review(ctx, q, parts, observations)
    except ProviderError:
        if not ctx.fallback:
            raise
        return True
    for item in review:
        row = rows[item["id"] - 1]
        if item["supported"]:
            if evidence.system_result(row):
                row["reviewed"] = True
                continue
            if (
                item["text"].strip()
                and row["status"] != "blocked"
                and (row["cards"] or any(r.get("comparison") for r in row["reads"]))
                and evidence.sourced_labels(item["text"], row["cards"], row["subject"])
            ):
                row["text"] = item["text"].strip()
                row["reviewed"] = True
        else:
            issue(row, q, "conflict")
            row["unsupported_evidence"] = True
            row["unverified_parts"] = item["missing"]
    return False


def ordered(values):
    return list(dict.fromkeys(values))


def next_choices(ctx, rows, proof):
    terms = []
    paths = []
    for row in rows:
        if row["status"] == "pending" and row.get("reason") not in ("selection", "draft"):
            continue
        for card in row["cards"]:
            if card.get("related"):
                continue
            if card["category"] == "term":
                terms.append(card["key"])
            else:
                paths.append(card["key"])
    ctx.terms = tuple(ordered(terms))
    if stage := (proof.get("rfq") or {}).get("stage"):
        terms.append("rfq." + stage)
    # Use the visible order of suggestions, never the order of catalogue matches.
    if not paths:
        paths = [step for key in terms for step in ctx.catalog.next_for(key)]
    if not paths and not terms and rows and all(r["kind"] == "clarify" for r in rows):
        # A clarification does not replace the last visible sequence with
        # an empty one. Resolve the identifiers again in the current role.
        paths = deliberation.previous(ctx)
        if paths:
            ctx.observed_choice = ctx.history.get("choice_target", {})
    ctx.choices = ordered(paths or terms)[: deliberation.LIMIT]
    return [dict(key=k, title=ctx.catalog.card(k)["title"]) for k in ctx.choices]


def plain(row):
    lines = [row["text"]]
    for card in row["cards"]:
        lines.extend(evidence.lines(card))
    lines.extend(r["text"] for r in row["reads"])
    lines.append(row.get("note", ""))
    return "\n".join(ordered(x for x in lines if x))


def finish(ctx, q, rows, results, options, *, degraded=False):
    # Keep existing evidence panels, signed continuations and references intact.
    primary = next((r for r in results if (r.get("proof") or {}).get("context")), None)
    primary = primary or next(
        (r for r in results if not (r.get("proof") or {}).get("destination")), None
    )
    primary = primary or (results[0] if results else {})
    base = dict(primary) if primary else q.result("", q.t("业务依据", "Product evidence"))
    proof = base.get("proof") or {}
    terms = [c for row in rows for c in row["cards"] if c["category"] == "term"]
    if terms:
        proof["definitions"] = terms
        if primary:
            proof["live_answer"] = primary["answer"]
        base["proof"] = proof
    elif not primary:
        base.pop("proof", None)
    supplements = [r for r in results if r is not primary]
    if supplements:
        proof["additional"] = [s["proof"] for s in supplements if s.get("proof")]
        base["proof"] = proof
        base["sources"] = [s for r in results for s in r.get("sources", ())]
    for result in results:
        if "interaction" in result:
            base["interaction"] = result["interaction"]
    keys = ordered(read["tool"] for row in rows for read in row["reads"])
    steps = [
        dict(tool=k, title=live.NAMES[k].split("|")[q.en] if k in live.NAMES else title(k, q.en))
        for k in keys
    ]
    if any(row["cards"] for row in rows):
        steps.insert(0, dict(tool=knowledge.EXPLAIN, title=title(knowledge.EXPLAIN, q.en)))
    main = keys[0] if keys else knowledge.EXPLAIN if steps else "welcome" if options else "clarify"
    trace = ctx.trace(main, steps=steps)
    trace.update(
        version=2,
        goals=rows,
        choices=next_choices(ctx, rows, proof),
        pending=sum(r["status"] == "pending" for r in rows),
    )
    base.update(
        answer="\n\n".join(plain(row) for row in rows), agent=trace, mode=settings.AI_PROVIDER
    )
    if degraded:
        base.update(degraded=True, mode="local")
    if options and all(r["kind"] == "talk" for r in rows):
        choices = guide.choices(q.req, q.en)
        base["guidance"] = dict(
            kind="welcome", options=[dict(key=k, title=choices[k]) for k in options]
        )
    return base


def offline_target(ctx, local, rows, text):
    """Only isolate a work question when the other questions are independent facts."""
    matches = [intent.identify(copy(ctx), row["subject"]) for row in rows]
    positions = [i for i, item in enumerate(matches) if item and item.tool == local.tool]
    if len(positions) != 1:
        return rows[0], text
    index = positions[0]
    owner = rows[index]
    if local.tool not in intent.PLANNERS or local.problem:
        return owner, text
    for i, (row, item) in enumerate(zip(rows, matches, strict=True)):
        if i == index:
            continue
        part = row["subject"]
        if (
            not part.endswith(("?", "？"))
            or not item
            or item.tool not in intent.basic_requests(part)
            or intent.problem(calendar.words(part))
            or intent.WORK.search(calendar.words(part))
        ):
            return owner, text
    return owner, owner["subject"]


def offline(ctx, q, parts):
    # Keep each request visibly unverified by the model. Independent basic
    # facts may be answered locally. Never split a business query into
    # broader reads that would lose an owner, deadline or restriction.
    rows = [missing(q, i, p, "unavailable") for i, p in parts.items()]
    results = []
    supplied = set()

    def retain(row, tool, source):
        if tool not in ctx.reads or tool in supplied or len(results) >= 6:
            return
        try:
            answer = live.read(ctx, q, tool, source)
        except (ValidationError, PermissionDenied, NotFound, Http404, calendar.Unclear):
            return
        if not answer or ctx.draft or answer.get("interaction"):
            return
        proof = answer.get("proof") or {}
        row["reads"].append(
            dict(
                tool=tool,
                text=answer["answer"],
                title=proof.get("title", ""),
                to=proof.get("to", ""),
                index=len(results),
            )
        )
        results.append(answer)
        supplied.add(tool)

    if len(parts) == 1 and (phrase := targets.target(q.text)):
        candidates = ctx.view_index.matches(phrase)
        if len(candidates) == 1:
            row = rows[0]
            row.update(kind="open", status="grounded", binding="offline", limits=[])
            row.pop("reason", None)
            row.pop("note", None)
            destinations.present(ctx, q, row, next(iter(candidates)), results)
            return finish(ctx, q, rows, results, [], degraded=True)
    local = intent.identify(ctx, q.text)
    if local and local.tool == knowledge.EXPLAIN and ctx.business:
        for row in rows:
            row["cards"] = [
                ctx.catalog.card(k)
                for k in knowledge.matches(row["subject"])
                if ctx.catalog.category(k) == "term"
            ]
    elif local and local.tool != "prepare_action":
        owner, source = offline_target(ctx, local, rows, q.text)
        retain(owner, local.tool, source)
    for row in rows:
        for tool in intent.basic_requests(row["subject"]):
            retain(row, tool, row["subject"])
    return finish(ctx, q, rows, results, [], degraded=True)


def run(ctx, q):
    runtime.authorize(ctx)
    ctx.reads = live.available(ctx)
    parts = deliberation.passages(q.text)
    try:
        plan = deliberation.propose(ctx, q, parts)
    except ProviderError:
        if not ctx.fallback:
            raise
        return offline(ctx, q, parts)
    results = []
    rows = []
    for goal in plan["goals"]:
        rows.append(available(ctx, q, goal, parts, results, rows))
    check_gaps(ctx, q, rows, parts)
    protect_dependents(q, rows)
    base = finish(ctx, q, rows, results, plan["options"])
    advice.advise(ctx, base, remote=True)
    if len(ctx.req.model_attempts) == 1:
        degraded = feedback(ctx, q, parts, rows)
        protect_dependents(q, rows)
        if degraded:
            base["review_failed"] = True
        base["answer"] = "\n\n".join(plain(row) for row in rows)
        base["agent"].update(
            pending=sum(r["status"] == "pending" for r in rows),
            choices=next_choices(ctx, rows, base.get("proof") or {}),
        )
    if any(r["status"] == "pending" for r in rows):
        # A later check may have invalidated an earlier proposal. Do not
        # persist an editable action from an incomplete or rejected plan.
        ctx.draft = None
        if (base.get("interaction") or {}).get("draft"):
            base.pop("interaction")
        for row in rows:
            for card in row["cards"]:
                card.pop("form_ready", None)
    return destinations.movement(base, rows)
