# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Compare a plan to live evidence. Never resend a model request or run an operational command."""

from django.http import Http404
from rest_framework.exceptions import ValidationError

from ..access import DESK, SALES, STAFF, Conflict, record_event, require, revise
from ..boards.base import BOARDS
from ..boards.forms import pair
from ..boards.related import permitted_batch
from ..dispatches.common import SLUG
from ..models import Shipment, Stage
from ..records import text_input
from . import referrals
from .actions import persist, propose
from .basis import show
from .engine import build, digest
from .intake import validate_payload


def readable(req, row):
    board = {"notice": SLUG, "service": "service-cases", "submission": "client-papers"}.get(
        row["kind"]
    )
    return not board or req.member.role in BOARDS[board].read


def compare(old, live, req):
    rows = []
    for key in sorted(set(old) | set(live)):
        a, b = old.get(key), live.get(key)
        target = b or a
        if not readable(req, target):
            continue
        if a == b and not b["alert"]:
            continue
        before = a and a["value"]
        after = b and b["value"]
        if before == after and a != b and all(isinstance(v["revision"], int) for v in (a, b)):
            before = [show(v, "v" + str(a["revision"])) for v in before]
            after = [show(v, "v" + str(b["revision"])) for v in after]
        rows.append(
            dict(
                kind=target["kind"],
                ref=target["ref"],
                to=target["to"],
                before=before,
                after=after,
                changed=a != b,
                alert=bool(b and b["alert"]),
            )
        )
    return rows


def quote_evidence(data):
    rows = {}
    item = data.get("source") or {}
    path = "/inbox/" + str(item["id"]) if item else ""

    def add(kind, key, reference, value, to="", revision=None):
        rows[kind + "-" + key] = dict(
            kind=kind,
            ref=reference,
            to=to,
            value=value if isinstance(value, list) else [value, value],
            revision=revision,
            alert=False,
        )

    if item:
        add(
            "source",
            "1",
            item["number"],
            show(item["state"], item["subject"]),
            path,
            item["version"],
        )
    for field, value in data["facts"].items():
        add("field", field, field, str(value), path)
    memory = data.get("memory") or {}
    scope = data.get("history_scope")
    if scope:
        matches = scope["comparable"]
        add(
            "history_scope",
            "1",
            "",
            [f"{matches} 份可比", f"{matches} comparable"],
            path,
            digest([scope, memory.get("signature")]),
        )
    for field, source in memory.get("suggestions", {}).items():
        if data.get("sources", {}).get(field) != "memory":
            continue
        number = source.get("support", len(source["examples"]))
        examples = show(*(x["number"] + " v" + str(x["version"]) for x in source["examples"][:3]))
        add(
            "history_field",
            field,
            field,
            [show(f"{number} 份一致", examples), show(f"{number} matches", examples)],
            path,
            digest(source),
        )
    if data.get("deadline"):
        add("deadline", "1", item.get("number", ""), data["deadline"], path)
    if data.get("customer"):
        customer = data["customer"]
        add(
            "client",
            "1",
            customer["number"],
            customer["name"],
            f"/customers/{customer['id']}",
            customer["version"],
        )
    if data.get("objective"):
        item = data["objective"]
        add("objective", "1", "", item["strategy"], revision=item.get("source"))
    for opt in data.get("offers", []):
        number = opt["number"]
        text = show(
            opt["carrier"], opt["currency"] + " " + opt["buy"] + " / " + opt["sell"], opt["arrival"]
        )
        state = (
            "建议|Preferred"
            if opt["recommended"]
            else "可选|Eligible"
            if opt["eligible"]
            else "未达条件|Ineligible"
        )
        add(
            "price",
            number,
            number,
            [show(text, t) for t in pair(state)],
            f"/rates/{opt['rate_id']}",
            digest(opt),
        )
    return rows


def linked(req, job):
    result = []
    pending = list(
        job.tasks.filter(workspace=req.workspace, managed=True, completed_at=None)
        .select_related("owner__user")
        .order_by("due_on", "pk")
    )
    for t in permitted_batch(req, pending):
        result.append(
            dict(
                id=t.pk,
                number=t.number,
                to=t.work_link,
                title=t.title,
                due=t.due_on,
                owner=t.owner.user.username if t.owner and t.owner.active else "",
                priority=t.priority,
                version=t.version,
            )
        )
    return result


def next_source(p):
    if p.state == "review":
        return p.inputs
    if p.state != "done":
        return None
    request = {"lang": p.inputs["lang"], "use_history": p.inputs.get("use_history", True)}
    if p.bill_id or p.kind == "prebill":
        return p.inputs
    if p.quote_id:
        # A new edition is a different commercial decision. It must not inherit the old conversion.
        target = Shipment.objects.filter(workspace_id=p.workspace_id, quote_id=p.quote_id).first()
        if target:
            return dict(request, shipment=target.pk)
    elif p.shipment_id:
        if code := p.inputs.get("profit_currency"):
            request["profit_currency"] = code
        return dict(request, shipment=p.shipment_id)
    elif p.task_id and p.enquiry_id and p.enquiry.state not in ("won", "archived", "quoted"):
        return dict(request, source=p.enquiry_id)
    return None


def dependencies(req, job, rows, live):
    """Links indicate what needs checking, never a claim that a downstream record is invalid."""
    if job.stage in Stage.terminal():
        return []
    downstream = []
    kinds = {r["kind"] for r in rows if r["alert"] or r["changed"] and r["before"] is not None}
    current = [r for r in live.values() if readable(req, r)]

    def add(purpose, source, targets, path):
        if kinds & source:
            related = [dict(ref=r["ref"], to=r["to"]) for r in current if r["kind"] in targets]
            downstream.append(
                dict(purpose=purpose, to=path, records=related[:6], total=len(related))
            )

    job_path = f"/shipments/{job.pk}"
    schedules = {"carrier", "target", "master", "booking", "air", "flight", "leg"}
    add("margin", {"cost", "margin"}, {"cost", "margin"}, job_path + "?tab=results")
    add("service", {"service", "submission"}, {"service", "submission"}, job_path)
    add("timing", schedules, {"target", "flight", "booking", "leg", "master"}, job_path)
    add(
        "documents",
        {
            "document",
            "submission",
            "broker",
            "bill",
            "unit",
            "claim",
            "delivery",
            "container",
            "booking",
            "flight",
            "master",
        },
        {"broker", "bill", "document", "submission"},
        job_path + "?tab=documents",
    )
    add(
        "handover",
        {"broker", "bill", "claim", "delivery", "carrier", "unit", "container", "air"},
        {"broker", "bill", "claim", "delivery", "unit", "carrier"},
        job_path,
    )
    if req.member.role in BOARDS[SLUG].read:
        add(
            "notify",
            schedules | {"notice", "broker", "bill", "claim", "delivery", "job"},
            {"notice"},
            f"/work/{SLUG}?shipment={job.pk}",
        )
    return downstream


def live_check(req, p):
    require(req, STAFF)
    review = p.state == "review"
    answer = dict(
        status="inactive",
        rows=[],
        duties=[],
        impacts=[],
        shipment=None,
        target=None,
        token=None,
        operation=None,
        version=p.version,
        open_actions=0,
    )
    inputs = next_source(p)
    if not inputs:
        return answer, None
    if not inputs.get("shipment") and p.kind == "quote":
        require(req, DESK)
    # Reproduce the exact original computation before deciding whether a proposal expired.
    try:
        if p.kind == "prebill":
            from .prebill.analysis import analyze

            result = analyze(req, inputs)
        else:
            result = build(
                req,
                validate_payload(inputs),
                p.actor if review else req.member,
                p.priced if review or p.kind == "job" else None,
            )
    except (ValidationError, Http404):
        answer["status"] = "invalid"
        return answer, None
    current = result["brief"]
    old = p.brief
    job = result["shipment"]
    if p.kind == "prebill":
        from urllib.parse import urlencode

        from .prebill.service import watch

        rows = compare(watch(old), watch(current), req)
        answer["target"] = dict(to="/analytics?" + urlencode(p.inputs["scope"]), number=p.number)
    elif p.bill_id:
        from .billplans import changes

        rows = compare(changes(old), changes(current), req)
        answer["target"] = dict(to=f"/bills/{p.bill_id}", number=p.bill.number)
    elif job:
        rows = compare(old.get("_watch", {}), current["_watch"], req)
        answer["duties"] = linked(req, job)
        answer["shipment"] = job.pk
        answer["impacts"] = dependencies(req, job, rows, current["_watch"])
        url = f"/shipments/{job.pk}"
        if code := inputs.get("profit_currency"):
            url += f"?tab=results&currency={code}"
        answer["target"] = dict(to=url, number=job.number)
    else:
        rows = compare(quote_evidence(old), quote_evidence(current), req)
        if result["enquiry"]:
            mail = result["enquiry"]
            answer["target"] = dict(to=f"/inbox/{mail.pk}", number=mail.number)
    changed = result["signature"] != p.signature
    if old.get("day") != current.get("day"):
        rows.append(
            dict(
                kind="date",
                ref=p.number,
                to="",
                alert=False,
                before=pair(old.get("day") or ""),
                after=pair(current["day"]),
                changed=True,
            )
        )
    answer["rows"] = sorted(rows, key=lambda r: (not r["alert"], not r["changed"]))
    answer["open_actions"] = sum(not v.get("task") for v in current["actions"])
    answer["status"] = ("current" if not changed else "expired") if review else "following"
    if getattr(p, "replacement", None) or not changed or referrals.pending(p):
        return answer, None
    if review:
        if p.actor_id != req.member.pk:
            return answer, None
        previous = old.get("source") or {}
        latest = current.get("source") or {}
        # Different source material calls for an explicit review of any hand-entered overrides.
        if (
            not job
            and previous != latest
            and (p.inputs.get("fields") or "deadline" in p.inputs or p.inputs.get("reading"))
        ):
            return answer, None
        if (
            not job
            and not p.bill_id
            and p.kind != "prebill"
            and p.priced != (req.member.role in SALES)
        ) or (job and p.priced != req.commercial):
            return answer, None
    elif job and (job.stage in Stage.terminal() or not rows and not answer["open_actions"]):
        return answer, None
    elif current.get("block") in ("existing", "conflict", "amendment", "loadsheet", "model_review"):
        return answer, None
    elif not job and not answer["open_actions"]:
        return answer, None
    answer["operation"] = "refresh" if review else "continue"
    answer["token"] = digest(
        [p.pk, p.version, req.member.pk, result["signature"], answer["duties"]]
    )
    return answer, result


def follow(req, p):
    observed = text_input(req, "token", 64)
    reason = text_input(req, "reason", 600)
    view, result = live_check(req, p)
    if not result or view["token"] != observed:
        raise Conflict("办理状态或依据有变化，请重新检查。")
    after = p.state == "done"
    if p.kind == "prebill":
        new = persist(req, result, p, continued=after)
    else:
        new = propose(req, p, forwarded=result["inputs"], continued=after, priced=result["priced"])
    if new.signature != result["signature"]:
        raise Conflict("依据已更新，请重新检查。")
    if after:
        revise(p)
    record_event(
        req,
        p,
        "continue_plan" if after else "refresh_plan",
        successor=new.number,
        previous=p.signature,
        current=new.signature,
        reason=reason,
        changes=sorted({r["kind"] for r in view["rows"] if r["changed"]}),
    )
    return new
